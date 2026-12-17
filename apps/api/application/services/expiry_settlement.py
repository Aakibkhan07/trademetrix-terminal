"""Settle paper option positions that are still open when their contract expires.

An index option that is not closed before expiry is settled by the exchange at its
intrinsic value against the index close: ``max(spot - strike, 0)`` for a call and
``max(strike - spot, 0)`` for a put. The paper book had no such step, so a contract
left open past 3:30 PM on expiry day stayed on the positions screen forever, priced
from a stale last trade.

This closes each such position with a paper order at that settlement price,
``source="expiry_settlement"``. It only ever touches the paper book.
"""

from __future__ import annotations

import logging
from datetime import date, datetime, time, timedelta, timezone

from core.db import get_supabase
from core.models import (
    Exchange,
    InstrumentType,
    NormalizedOrder,
    OptionType,
    OrderSide,
    OrderType,
    ProductType,
)
from core.safe_query import async_safe_execute
from market.fyers_symbols import INDEX_SPOT, parse_option_symbol

logger = logging.getLogger(__name__)

IST = timezone(timedelta(hours=5, minutes=30))
#: Settle a few minutes after the 3:30 PM close, once the closing ticks are in.
SETTLE_AFTER = time(15, 31)
SOURCE = "expiry_settlement"
#: The paper book refuses a fill at zero rupees, so a contract that expires worthless
#: settles at one tick (5 paise), the lowest price the exchange quotes.
MIN_SETTLE_PRICE = 0.05


def intrinsic_value(option_type: str, strike: float, spot: float) -> float:
    """Exchange settlement value of an index option at expiry."""
    if spot <= 0 or strike <= 0:
        return 0.0
    if option_type.upper() == "CE":
        return round(max(spot - strike, 0.0), 2)
    return round(max(strike - spot, 0.0), 2)


def is_due(expiry: date, now: datetime) -> bool:
    """True once a contract with this expiry can be settled."""
    today = now.astimezone(IST).date()
    if expiry < today:
        return True
    return expiry == today and now.astimezone(IST).time() >= SETTLE_AFTER


async def open_paper_option_positions() -> list[dict]:
    """Net open paper option positions, one row per user and symbol, read from filled orders."""
    rows = await async_safe_execute(
        get_supabase().table("orders")
        .select("user_id, symbol, side, quantity, filled_quantity")
        .eq("status", "FILLED")
        .eq("broker", "paper")
    ) or []
    net: dict[tuple[str, str], int] = {}
    for r in rows:
        symbol = str(r.get("symbol") or "")
        if not symbol.upper().endswith(("CE", "PE")):
            continue
        qty = int(r.get("filled_quantity") or r.get("quantity") or 0)
        signed = qty if str(r.get("side", "")).upper() == "BUY" else -qty
        key = (str(r.get("user_id") or ""), symbol)
        net[key] = net.get(key, 0) + signed
    return [
        {"user_id": uid, "symbol": sym, "quantity": q}
        for (uid, sym), q in net.items()
        if uid and q != 0
    ]


async def _spot_price(underlying: str, user_id: str) -> float:
    from market.live_quotes import live_ltps

    spot_symbol = INDEX_SPOT.get(underlying.upper())
    if not spot_symbol:
        return 0.0
    prices = await live_ltps([spot_symbol], user_id=user_id)
    return float(prices.get(spot_symbol) or 0.0)


async def settle_expired_positions(now: datetime | None = None) -> list[dict]:
    """Close every due expired paper option position. Returns what was settled."""
    from engine.gate import execute_order

    now = now or datetime.now(IST)
    settled: list[dict] = []
    for pos in await open_paper_option_positions():
        parsed = parse_option_symbol(pos["symbol"])
        if not parsed or not parsed.get("expiry") or not is_due(parsed["expiry"], now):
            continue
        spot = await _spot_price(parsed["underlying"], pos["user_id"])
        if spot <= 0:
            logger.warning(
                "Expiry settlement skipped for %s %s: no index price for %s",
                pos["user_id"], pos["symbol"], parsed["underlying"],
            )
            continue
        price = max(intrinsic_value(parsed["option_type"], float(parsed["strike"]), spot), MIN_SETTLE_PRICE)
        qty = pos["quantity"]
        order = NormalizedOrder(
            symbol=pos["symbol"],
            exchange=Exchange.BSE if str(parsed.get("exchange", "")).upper() == "BSE" else Exchange.NSE,
            side=OrderSide.SELL if qty > 0 else OrderSide.BUY,
            order_type=OrderType.MARKET,
            product=ProductType.INTRADAY,
            quantity=abs(qty),
            price=price,
            # The contract itself, so the stored row reads as an option settlement and not
            # as an equity order (Dec 17 the row came out as instrument_type EQ).
            instrument_type=InstrumentType.OPT,
            strike_price=float(parsed["strike"]),
            option_type=OptionType(str(parsed["option_type"]).upper()),
            expiry_date=parsed["expiry"].isoformat(),
            is_paper=True,
            source=SOURCE,
            reason=f"Expired {parsed['expiry'].isoformat()}, settled at {price:.2f} (index {spot:.2f})",
        )
        result = await execute_order(pos["user_id"], order, source=SOURCE)
        logger.info(
            "Expiry settlement (paper) %s %s x%d at %.2f (index %.2f): %s %s",
            pos["user_id"], pos["symbol"], abs(qty), price, spot, result.status, result.message,
        )
        settled.append({**pos, "price": price, "spot": spot, "status": result.status})
    return settled
