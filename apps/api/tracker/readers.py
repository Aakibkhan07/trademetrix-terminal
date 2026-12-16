"""Read-only trade-book readers for Fyers v3 and Dhan v2.

Each reader issues exactly one kind of request: an HTTP GET on the broker's trade-book
endpoint. Parsing is split into pure functions so it can be tested against recorded
payloads without a network.

Endpoints
---------
* Fyers v3: ``GET /api/v3/tradebook`` -> ``{"s": "ok", "tradeBook": [...]}``. Only executed
  trades appear; ``orderDateTime`` is IST in ``DD-MMM-YYYY hh:mm:ss``; ``side`` is 1 (buy)
  or -1 (sell); ``tradeNumber`` comes from the exchange.
* Dhan v2: ``GET /v2/trades`` -> list of trades for the day. ``exchangeTime`` is IST in
  ``YYYY-MM-DD HH:MM:SS``. Dhan has said ``exchangeTradeId`` is not populated reliably, so
  the dedupe key is built from the order id plus the fill's time, quantity and price.
"""

from __future__ import annotations

import logging
from datetime import datetime

import httpx

from core.config import settings
from tracker.models import IST, TradeRow

logger = logging.getLogger(__name__)


class TrackerFetchError(Exception):
    """The broker did not return a usable trade book (transient; retry next cycle)."""


class TrackerAuthError(TrackerFetchError):
    """The broker rejected the access token; the client must reconnect the broker."""


# ---------------------------------------------------------------- shared helpers

_PRODUCT_MAP = {
    "INTRADAY": "MIS", "MIS": "MIS",
    "MARGIN": "NRML", "NRML": "NRML",
    "CNC": "CNC", "MTF": "MTF", "CO": "CO", "BO": "BO",
}


def _product(raw: object) -> str:
    return _PRODUCT_MAP.get(str(raw or "").upper(), str(raw or "").upper() or "MIS")


def _num(v: object, default: float = 0.0) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


# ---------------------------------------------------------------- Fyers v3

_FYERS_SEGMENT = {10: "EQ", 11: "FO", 12: "CD", 20: "COM"}
_FYERS_EXCHANGE = {10: "NSE", 11: "MCX", 12: "BSE"}


def _fyers_display(symbol: str) -> str:
    s = symbol.split(":", 1)[-1]
    for suffix in ("-EQ", "-BE", "-INDEX"):
        if s.endswith(suffix):
            return s[: -len(suffix)]
    return s


def _fyers_segment(item: dict) -> str:
    seg = item.get("segment")
    try:
        seg = int(seg)
    except (TypeError, ValueError):
        seg = None
    if seg in _FYERS_SEGMENT:
        return _FYERS_SEGMENT[seg]
    sym = str(item.get("symbol", ""))
    if sym.endswith(("CE", "PE", "FUT")):
        return "FO"
    return "EQ"


def parse_fyers_time(value: str) -> datetime:
    """``02-Dec-2026 10:15:32`` (IST) -> aware datetime."""
    return datetime.strptime(value.strip(), "%d-%b-%Y %H:%M:%S").replace(tzinfo=IST)


def parse_fyers_trade(item: dict) -> TradeRow:
    symbol = str(item.get("symbol", ""))
    order_no = str(item.get("orderNumber") or item.get("id") or "")
    trade_no = str(item.get("tradeNumber") or "")
    if not order_no or not trade_no:
        raise ValueError(f"Fyers trade without orderNumber/tradeNumber: {item!r}")
    side = "BUY" if int(item.get("side", 0)) == 1 else "SELL"
    exch_code = item.get("exchange")
    exchange = symbol.split(":", 1)[0] if ":" in symbol else _FYERS_EXCHANGE.get(exch_code, "NSE")
    return TradeRow(
        broker="fyers",
        broker_trade_key=f"{order_no}:{trade_no}",
        order_id=order_no,
        symbol=symbol,
        display_symbol=_fyers_display(symbol),
        exchange=exchange,
        segment=_fyers_segment(item),
        product=_product(item.get("productType")),
        side=side,
        quantity=int(_num(item.get("tradedQty"))),
        price=round(_num(item.get("tradePrice")), 2),
        traded_at=parse_fyers_time(str(item.get("orderDateTime", ""))),
        exchange_order_id=str(item.get("exchangeOrderNo") or ""),
        trade_number=trade_no,
        raw=item,
    )


def _unwrap(adapter):
    """The broker adapter behind a ``CircuitBreakerBroker`` wrapper, or ``adapter``.

    ``create_broker`` hands out adapters wrapped in a circuit breaker. The readers
    use adapter internals (the Fyers HTTP client, the Dhan headers) that the wrapper
    does not forward, so reading through the wrapper raised AttributeError on every
    sync once a broker token was valid.
    """
    inner = getattr(adapter, "_inner", None)
    return inner if inner is not None else adapter


async def fetch_fyers_tradebook(adapter) -> list[TradeRow]:
    """Read today's Fyers trade book through an authenticated ``FyersAdapter``."""
    from brokers.fyers_http import FyersWAFError

    adapter = _unwrap(adapter)

    try:
        resp = await adapter._http.request(
            "GET", "/api/v3/tradebook", cache_ttl=0.0, caller="tracker_tradebook",
        )
    except FyersWAFError as e:
        raise TrackerFetchError(f"Fyers blocked the request: {e}") from e
    if resp.status_code in (401, 403):
        raise TrackerAuthError(f"Fyers rejected the token (HTTP {resp.status_code})")
    try:
        data = resp.json()
    except Exception as e:  # noqa: BLE001
        raise TrackerFetchError(f"Fyers returned non-JSON (HTTP {resp.status_code})") from e
    if data.get("s") != "ok":
        msg = str(data.get("message", "unknown"))
        if any(w in msg.lower() for w in ("token", "authenticat", "unauthor")):
            raise TrackerAuthError(f"Fyers: {msg}")
        raise TrackerFetchError(f"Fyers tradebook error: {msg}")
    rows = []
    for item in data.get("tradeBook") or []:
        try:
            rows.append(parse_fyers_trade(item))
        except (ValueError, KeyError) as e:
            logger.warning("Skipping unparseable Fyers trade: %s", e)
    return rows


# ---------------------------------------------------------------- Dhan v2

_DHAN_SEGMENT = {
    "NSE_EQ": ("NSE", "EQ"), "BSE_EQ": ("BSE", "EQ"),
    "NSE_FNO": ("NSE", "FO"), "BSE_FNO": ("BSE", "FO"),
    "NSE_CURRENCY": ("NSE", "CD"), "BSE_CURRENCY": ("BSE", "CD"),
    "MCX_COMM": ("MCX", "COM"),
}


def parse_dhan_time(value: str) -> datetime:
    """``2026-12-02 10:15:32`` (IST) -> aware datetime."""
    return datetime.strptime(value.strip()[:19], "%Y-%m-%d %H:%M:%S").replace(tzinfo=IST)


def _dhan_display(item: dict) -> str:
    sym = item.get("tradingSymbol") or item.get("customSymbol") or str(item.get("securityId", ""))
    opt = str(item.get("drvOptionType") or "").upper()
    strike = item.get("drvStrikePrice")
    expiry = str(item.get("drvExpiryDate") or "")
    if opt in ("CALL", "PUT") and strike not in (None, "", "NA") and expiry not in ("", "NA"):
        try:
            exp = datetime.strptime(expiry[:10], "%Y-%m-%d").strftime("%d %b").upper()
            base = str(sym).split("-")[0]
            strike_txt = f"{float(strike):g}"
            return f"{base} {exp} {strike_txt} {'CE' if opt == 'CALL' else 'PE'}"
        except ValueError:
            pass
    return str(sym)


def parse_dhan_trade(item: dict) -> TradeRow:
    order_id = str(item.get("orderId") or "")
    when = item.get("exchangeTime") or item.get("updateTime") or item.get("createTime") or ""
    if not order_id or not when or when == "NA":
        raise ValueError(f"Dhan trade without orderId/exchangeTime: {item!r}")
    qty = int(_num(item.get("tradedQuantity")))
    price = round(_num(item.get("tradedPrice")), 2)
    exchange, segment = _DHAN_SEGMENT.get(str(item.get("exchangeSegment", "")), ("NSE", "EQ"))
    trade_id = str(item.get("exchangeTradeId") or "")
    key = f"{order_id}:{trade_id}:{when}:{qty}:{price:.2f}"
    return TradeRow(
        broker="dhan",
        broker_trade_key=key,
        order_id=order_id,
        symbol=str(item.get("tradingSymbol") or item.get("securityId") or ""),
        display_symbol=_dhan_display(item),
        exchange=exchange,
        segment=segment,
        product=_product(item.get("productType")),
        side="BUY" if str(item.get("transactionType", "")).upper() == "BUY" else "SELL",
        quantity=qty,
        price=price,
        traded_at=parse_dhan_time(str(when)),
        exchange_order_id=str(item.get("exchangeOrderId") or ""),
        trade_number=trade_id,
        raw=item,
    )


async def fetch_dhan_tradebook(adapter) -> list[TradeRow]:
    """Read today's Dhan trade book through an authenticated ``DhanAdapter``."""
    adapter = _unwrap(adapter)
    client = await adapter._get_client()
    try:
        resp = await client.get(
            f"{adapter._base_url}/trades",
            headers=adapter._headers(),
            timeout=httpx.Timeout(settings.broker_request_timeout, connect=settings.broker_connect_timeout),
        )
    except httpx.HTTPError as e:
        raise TrackerFetchError(f"Dhan request failed: {e}") from e
    if resp.status_code in (401, 403):
        raise TrackerAuthError(f"Dhan rejected the token (HTTP {resp.status_code})")
    try:
        data = resp.json()
    except Exception as e:  # noqa: BLE001
        raise TrackerFetchError(f"Dhan returned non-JSON (HTTP {resp.status_code})") from e
    if isinstance(data, dict) and data.get("errorCode"):
        code = str(data.get("errorCode"))
        if code in ("DH-901", "DH-902"):
            raise TrackerAuthError(f"Dhan: {data.get('errorMessage', code)}")
        raise TrackerFetchError(f"Dhan tradebook error {code}: {data.get('errorMessage', '')}")
    items = data if isinstance(data, list) else (data.get("data") or [])
    rows = []
    for item in items:
        try:
            rows.append(parse_dhan_trade(item))
        except (ValueError, KeyError) as e:
            logger.warning("Skipping unparseable Dhan trade: %s", e)
    return rows


READERS = {"fyers": fetch_fyers_tradebook, "dhan": fetch_dhan_tradebook}
