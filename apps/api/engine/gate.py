import asyncio
import hashlib
import logging
import re
import time
from datetime import UTC, datetime, date

from core.config import settings
from core.constants import STRIKE_INTERVALS
from core.db import async_supabase, get_supabase
from core.models import NormalizedOrder, OptionType, OrderResult, OrderStatus
from core.safe_query import async_safe_execute, async_safe_single
from execution.models import ExecutionRequest
from market.instruments import blocked_message, resolve_for_order
from market.symbol_master import symbol_master
from risk.riskguard import RiskGuard

logger = logging.getLogger(__name__)


_order_locks: dict[str, asyncio.Lock] = {}
_order_lock_lock = asyncio.Lock()


async def _get_order_lock(client_order_id: str) -> asyncio.Lock:
    async with _order_lock_lock:
        if client_order_id not in _order_locks:
            _order_locks[client_order_id] = asyncio.Lock()
        return _order_locks[client_order_id]


def generate_client_order_id(
    user_id: str,
    symbol: str,
    side: str,
    *,
    source: str = "manual",
    strategy_id: str | None = None,
    signal_id: str | None = None,
) -> str:
    if source == "mirror" or signal_id:
        if signal_id:
            return hashlib.sha256(f"{user_id}:{signal_id}".encode()).hexdigest()[:32]
        return hashlib.sha256(f"{user_id}:{strategy_id or ''}:{symbol}:{side}".encode()).hexdigest()[:32]
    return hashlib.sha256(f"{user_id}:{symbol}:{side}:{time.time_ns()}".encode()).hexdigest()[:32]


def _classify_rejection(reason: str) -> str:
    r = reason.lower()
    if "kill switch" in r:
        return "KILL_SWITCH"
    if "daily loss" in r:
        return "DAILY_LOSS_CAP"
    if "max position size" in r:
        return "MAX_POSITION_SIZE"
    if "live_position_ceiling_unset" in r:
        return "LIVE_POSITION_CEILING_UNSET"
    if "max capital" in r:
        return "MAX_CAPITAL"
    if "drawdown" in r:
        return "MAX_DRAWDOWN"
    if "open positions" in r:
        return "MAX_OPEN_POSITIONS"
    if "invalid_lot_multiple" in r or "not a multiple of" in r:
        return "INVALID_LOT_MULTIPLE"
    if "invalid_quantity" in r or "positive number of units" in r:
        return "INVALID_QUANTITY"
    return "RISK_REJECTED"


async def _write_audit(
    user_id: str,
    action: str,
    order: NormalizedOrder,
    *,
    source: str = "manual",
    reason: str = "",
    broker: str = "",
):
    try:
        supabase = get_supabase()
        await async_supabase(lambda: supabase.table("audit_log").insert({
            "user_id": user_id,
            "action": action,
            "resource": "order",
            "source": source,
            "client_order_id": order.client_order_id or "",
            "reason": reason,
            "broker": broker or order.broker or "",
            "symbol": order.symbol,
            "side": order.side.value if order.side else "",
            "quantity": order.quantity,
            "intended_price": order.price or 0.0,
            "signal_id": "",
            "strategy_id": order.strategy_id or "",
            "details": {
                "price": order.price,
                "trigger_price": order.trigger_price,
                "order_type": order.order_type.value if order.order_type else "",
                "product": order.product.value if order.product else "",
                "instrument_type": order.instrument_type.value if order.instrument_type else "",
            },
        }).execute())
    except Exception:
        logger.exception("Failed to write audit log for user=%s", user_id)


async def _log_order(user_id: str, order: NormalizedOrder) -> None:
    try:
        supabase = get_supabase()
        data = order.model_dump(mode="json")
        for field in ("id", "run_id", "validity", "disclosed_quantity", "user_strategy_id"):
            if field in data and not data[field]:
                del data[field]
        data.pop("strategy_id", None)
        await async_supabase(lambda: supabase.table("orders").insert(data).execute())
    except Exception as e:
        logger.error("Failed to log order: %s", e)


async def _resolve_broker(user_id: str) -> str | None:
    supabase = get_supabase()
    creds = await async_safe_single(
        supabase.table("broker_credentials")
        .select("broker")
        .eq("user_id", user_id)
        .eq("is_active", True)
    )
    return creds.get("broker") if creds else None


def _normalized_to_execution_request(user_id: str, order: NormalizedOrder, broker: str, source: str) -> ExecutionRequest:
    return ExecutionRequest(
        user_id=user_id,
        broker=broker,
        symbol=order.symbol,
        exchange=order.exchange.value if hasattr(order.exchange, "value") else "NSE",
        side=order.side.value if hasattr(order.side, "value") else "",
        order_type=order.order_type.value if hasattr(order.order_type, "value") else "MARKET",
        product=order.product.value if hasattr(order.product, "value") else "INTRADAY",
        quantity=order.quantity,
        price=order.price or 0.0,
        trigger_price=order.trigger_price,
        disclosed_quantity=order.disclosed_quantity,
        validity=order.validity,
        instrument_type=order.instrument_type.value if hasattr(order.instrument_type, "value") else "EQ",
        strike_price=order.strike_price,
        expiry_date=order.expiry_date,
        option_type=order.option_type.value if order.option_type and hasattr(order.option_type, "value") else None,
        strategy_id=order.strategy_id,
        source=source,
        execution_request_id=order.client_order_id or "",
        is_paper=order.is_paper,
        reason=getattr(order, "reason", "") or "",
    )


def _oms_to_order_result(oms_order, order: NormalizedOrder) -> OrderResult:
    success = oms_order.state.value in ("FILLED", "PARTIAL", "PENDING")
    return OrderResult(
        success=success,
        broker_order_id=oms_order.broker_order_id or "",
        order=order,
        message=oms_order.message,
        status=oms_order.state.value.lower(),
        filled_qty=order.filled_quantity if success else 0,
        avg_price=order.average_price if success else 0.0,
    )


async def get_mirror_recipients(strategy_key: str) -> list[dict]:
    supabase = get_supabase()
    rows = await async_safe_execute(
        supabase.table("strategy_assignments")
        .select("user_id, profiles!user_id(email, full_name)")
        .eq("strategy_key", strategy_key)
        .eq("active", True)
        .eq("mirror_enabled", True)
    ) or []
    result = []
    for r in rows:
        profile = r.get("profiles") or {}
        result.append({
            "user_id": r["user_id"],
            "email": profile.get("email", ""),
            "full_name": profile.get("full_name", ""),
        })
    return result


async def scaled_qty(
    user_id: str,
    base_qty: int,
    price: float = 0.0,
    reference_capital: float = 0.0,
    lot_multiplier: float = 1.0,
) -> int:
    settings = await async_safe_single(
        get_supabase().table("risk_settings")
        .select("max_capital, max_position_size")
        .eq("user_id", user_id)
        .is_("strategy_id", "null")
    )
    if not settings:
        return base_qty

    max_capital = settings.get("max_capital", 0.0)
    max_position_size = settings.get("max_position_size", 0.0)

    scaled = int(base_qty * lot_multiplier)

    if reference_capital > 0 and max_capital > 0:
        ratio = max_capital / reference_capital
        scaled = int(scaled * ratio)

    if max_position_size > 0 and price > 0:
        max_qty = int(max_position_size / price)
        scaled = min(scaled, max_qty)

    return max(scaled, 1)


def _parse_option_symbol(symbol: str) -> tuple[str, date, float, str] | None:
    """Parse a Fyers option symbol -> (underlying, expiry, strike, option_type).

    Weekly ``NSE:NIFTY26D1624000CE`` and monthly ``NSE:NIFTY26DEC24000CE``. The old
    regex read the UI's ``NIFTY16DEC24000CE`` as 16 Dec 2024 with strike 000, so the
    snap below rewrote live and paper orders onto an expired contract.
    """
    from market.fyers_symbols import parse_option_symbol

    parsed = parse_option_symbol(symbol)
    if not parsed:
        return None
    exch = parsed["exchange"]
    return f"{exch}:{parsed['underlying']}", parsed["expiry"], parsed["strike"], parsed["option_type"]


async def _snap_to_itm_strike(user_id: str, order: NormalizedOrder) -> bool:
    """Rewrite an option order to the nearest in-the-money strike.

    CE → nearest strike at or below spot; PE → nearest strike at or above spot.
    Applies to ALL Nifty/Sensex option trades (paper + live, strategy + manual).
    Returns True when the symbol was rewritten.
    """
    if not order.symbol or not order.strike_price:
        return False
    parsed = _parse_option_symbol(order.symbol)
    if not parsed:
        return False
    underlying, expiry, cur_strike, opt_type = parsed
    if order.option_type not in (OptionType.CE, OptionType.PE):
        return False

    spot: float | None = None
    try:
        from market.cache import market_cache
        from market.fyers_symbols import INDEX_SPOT

        # The spot of *this* index. Substring checks used to send BANKNIFTY and FINNIFTY
        # to the NIFTY 50 spot, and SENSEX probed NIFTY 50 first, so a SENSEX order was
        # snapped to a ~24,000 strike that does not exist.
        index_spot = INDEX_SPOT.get(underlying.split(":")[-1].upper())
        if not index_spot:
            return False
        is_sensex = index_spot.startswith("BSE:")
        # Try market cache first (live ticks / previous quote poll)
        for probe in [index_spot]:
            q = market_cache.get_quote(probe)
            if q:
                lp = q.get("last_price") if isinstance(q, dict) else getattr(q, "last_price", 0)
                if lp and lp > 0:
                    spot = float(lp)
                    break
        if spot is None:
            from brokers.token_manager import TokenManager
            from brokers.fyers_adapter import FyersAdapter
            from core.constants import format_fyers_future_symbol
            session = await TokenManager(user_id, "fyers").get_session()
            if session:
                adapter = FyersAdapter()
                await adapter.authenticate({
                    "client_id": session.get("client_id", ""),
                    "access_token": session.get("access_token", ""),
                })
                fut_sym = format_fyers_future_symbol(underlying.split(':')[-1], expiry)
                try:
                    quotes = await adapter.get_quotes([fut_sym])
                    if quotes and getattr(quotes[0], "last_price", 0) > 0:
                        spot = float(quotes[0].last_price)
                except Exception:
                    pass
                if spot is None:
                    # fallback to index quote via broker
                    idx_sym = index_spot
                    try:
                        quotes = await adapter.get_quotes([idx_sym])
                        if quotes and getattr(quotes[0], "last_price", 0) > 0:
                            spot = float(quotes[0].last_price)
                    except Exception:
                        pass
        if spot is None or spot <= 0:
            # No real spot: leave the strike the trader chose. This used to snap against a
            # constant 24500 / 81000, i.e. pick a strike from a price that never existed.
            logger.warning("ITM snap skipped for %s: no live spot price", order.symbol)
            return False
    except Exception as e:
        logger.warning("ITM snap skipped for %s: %s", order.symbol, e)
        return False

    interval = STRIKE_INTERVALS.get(underlying.split(":")[-1].upper(), 50)
    if opt_type == "CE":
        itm_strike = int(spot // interval) * interval
    else:
        itm_strike = -(-int(spot) // interval) * interval
    if itm_strike <= 0 or int(itm_strike) == int(cur_strike):
        return False

    from market.fyers_symbols import option_symbol, parse_option_symbol

    raw_underlying = underlying.split(":")[-1]
    # Keep the contract's own form: a monthly stays monthly even when its expiry date
    # was only estimated from the symbol.
    was_monthly = bool((parse_option_symbol(order.symbol) or {}).get("monthly"))
    new_symbol = option_symbol(raw_underlying, expiry, itm_strike, opt_type, monthly=was_monthly or None)
    if "BSE" in underlying.upper() or raw_underlying.upper() == "SENSEX":
        new_symbol = new_symbol.replace("NSE:", "BSE:")
        order.exchange = order.exchange if str(order.exchange).upper() == "BSE" else order.exchange
        try:
            from core.models import Exchange
            order.exchange = Exchange.BSE
        except Exception:
            pass
    logger.info(
        "ITM snap: %s (spot %.2f, strike %.0f) → %s",
        order.symbol, spot, cur_strike, new_symbol,
    )
    order.symbol = new_symbol
    order.strike_price = float(itm_strike)
    order.expiry_date = expiry.isoformat()
    return True


def _validate_quantity_for_instrument(order: NormalizedOrder, broker: str) -> str:
    """Return a rejection reason, or "" when the requested quantity is acceptable.

    ``NormalizedOrder.quantity`` is UNITS everywhere in this system, so there is
    nothing here to convert. Every broker adapter forwards it as the broker order
    quantity unchanged (``dhan_adapter.py:136``, ``zerodha_adapter.py:100``,
    ``angelone_adapter.py:265``, ``upstox_adapter.py:184``, ``fyers_adapter.py:322``)
    and each parses ``quantity`` back out of broker responses as units; the paper
    fill engine fills it verbatim (``paper/fill_engine.py:30``); and the web client
    converts lots to units exactly once, ``lots * lotSize``
    (``components/trade/order-card.tsx:45``).

    This function must therefore never multiply. It previously did
    ``order.quantity = 10 * lot``, which discarded the strategy's risk-derived size
    and, for NIFTY at lot 65, turned every request into 650 units -- roughly
    Rs 1.56 crore notional at the index level then being quoted. That was a
    quantity *replacement*, not a snap.

    Lot size is no longer substring-matched against a hardcoded dict. It comes from
    :mod:`market.instruments`, the single canonical resolver, and an unresolvable
    contract blocks the order rather than falling back to a default. Cash equity has
    no lot contract and is exempt.

    Refusing is deliberate: silently rounding a strategy's size into a different
    trade is how an order stops being the one that was risk-checked.
    """
    qty = int(order.quantity or 0)
    if qty <= 0:
        return f"INVALID_QUANTITY: quantity must be a positive number of units, got {qty}"

    raw_type = getattr(order.instrument_type, "value", order.instrument_type) or ""
    if str(raw_type).upper() == "EQ":
        return ""  # cash equity carries no lot concept

    instrument = resolve_for_order(order, broker=broker)
    if instrument is None:
        # No authoritative provider can describe this contract, so there is no
        # security id, no segment and no lot size to validate against. Blocking is
        # the only safe answer: an order sized on an assumed lot is an order nobody
        # risk-checked. This is expected until Dhan instrument ingestion lands.
        return blocked_message(order.symbol, broker, str(raw_type))

    lot = instrument.lot_size
    if lot <= 0:
        return blocked_message(order.symbol, broker, str(raw_type))

    if qty % lot != 0:
        return (
            f"INVALID_LOT_MULTIPLE: quantity {qty} units is not a multiple of the "
            f"{lot}-unit contract lot for {instrument.broker_symbol} "
            f"({qty} = {qty // lot} x {lot} + {qty % lot} leftover units)"
        )
    return ""


async def execute_order(
    user_id: str,
    order: NormalizedOrder,
    *,
    source: str = "manual",
    idempotency_key: str | None = None,
) -> OrderResult:
    order.user_id = user_id
    order.source = source

    if idempotency_key:
        order.client_order_id = idempotency_key
    elif not order.client_order_id:
        order.client_order_id = generate_client_order_id(
            user_id,
            order.symbol,
            order.side.value if order.side else "",
            source=source,
            strategy_id=order.strategy_id,
        )

    lock = await _get_order_lock(order.client_order_id)
    async with lock:
        try:
            existing = await async_safe_single(
                get_supabase().table("orders")
                .select("*")
                .eq("user_id", user_id)
                .eq("client_order_id", order.client_order_id)
            )
            if existing:
                await _write_audit(user_id, "duplicate", order, source=source, reason="DUPLICATE_ORDER")
                return OrderResult(
                    success=True,
                    broker_order_id=existing.get("broker_order_id", ""),
                    message="DUPLICATE_ORDER",
                    status="duplicate",
                )

            order.signal_at = datetime.now(UTC)

            if not order.is_paper and not settings.live_orders_enabled:
                # Paper-only platform: a live request is filled on the paper book instead
                # of reaching the broker, whichever path sent it.
                logger.info("Live orders are off: %s %s for user=%s filled in paper (source=%s)",
                            order.symbol, getattr(order.side, "value", order.side), user_id, source)
                order.is_paper = True

            if order.is_paper:
                broker = "paper"
            else:
                broker = await _resolve_broker(user_id)
                if not broker:
                    order.status = OrderStatus.REJECTED
                    order.message = "NO_ACTIVE_BROKER"
                    await _write_audit(user_id, "rejected", order, source=source, reason="NO_ACTIVE_BROKER")
                    return OrderResult(success=False, message="No active broker configured. Connect a broker first.", status="rejected")
            order.broker = broker
            order.is_paper = order.is_paper or broker == "paper"

            if order.option_type and getattr(settings, "itm_strike_snap", False):
                await _snap_to_itm_strike(user_id, order)

            lot_reason = _validate_quantity_for_instrument(order, order.broker)
            if lot_reason:
                reason_code = _classify_rejection(lot_reason)
                order.status = OrderStatus.REJECTED
                order.message = reason_code
                await _write_audit(user_id, "rejected", order, source=source, reason=lot_reason)
                return OrderResult(success=False, message=lot_reason, status="rejected")

            riskguard = RiskGuard(user_id)
            risk_check = await riskguard.check_order(order)
            order.risk_checked_at = datetime.now(UTC)

            if not risk_check:
                reason_code = "RISK_CHECK_FAILED"
                order.status = OrderStatus.REJECTED
                order.message = reason_code
                await _write_audit(user_id, "rejected", order, source=source, reason=reason_code)
                return OrderResult(success=False, message=reason_code, status="rejected")

            if not risk_check.get("allowed"):
                reason_code = _classify_rejection(risk_check.get("reason", ""))
                order.status = OrderStatus.REJECTED
                order.message = reason_code
                await _write_audit(user_id, "rejected", order, source=source, reason=reason_code)
                return OrderResult(success=False, message=reason_code, status="rejected")

            broker_symbol = await symbol_master.resolve_symbol(order.symbol, broker)
            order.symbol = broker_symbol or order.symbol

            req = _normalized_to_execution_request(user_id, order, order.broker, source)
            from oms.manager import order_manager
            from oms.models import OMSOrderState

            try:
                oms_order = await order_manager.place_and_wait(req, timeout=20.0)
            except Exception as e:
                logger.error("place_and_wait raised for user=%s broker=%s: %s", user_id, order.broker, e)
                order.status = OrderStatus.REJECTED
                order.message = f"EXECUTION_ERROR: {e}"
                return OrderResult(success=False, message=str(e), status="error")

            success = oms_order.state in (
                OMSOrderState.FILLED, OMSOrderState.PARTIAL, OMSOrderState.PENDING,
            )
            order.broker_order_id = oms_order.broker_order_id or ""
            order.filled_quantity = oms_order.filled_quantity or 0
            order.average_price = oms_order.average_price or 0.0
            order.latency_ms = oms_order.latency_ms or 0.0
            if success:
                if oms_order.state == OMSOrderState.FILLED:
                    order.status = OrderStatus.FILLED
                    order.filled_at = oms_order.filled_at or datetime.now(UTC)
                elif oms_order.state == OMSOrderState.PARTIAL:
                    order.status = OrderStatus.PARTIALLY_FILLED
                    order.filled_at = oms_order.filled_at or datetime.now(UTC)
                else:
                    order.status = OrderStatus.PENDING
                order.message = oms_order.message or "Order placed successfully"
            else:
                order.status = OrderStatus.REJECTED
                order.message = oms_order.message or "PLACEMENT_FAILED"

            await _write_audit(
                user_id,
                "placed" if success else "failed",
                order,
                source=source,
                reason="" if success else (oms_order.message or "PLACEMENT_FAILED"),
                broker=order.broker,
            )
        finally:
            _order_locks.pop(order.client_order_id, None)
    result = _oms_to_order_result(oms_order, order)
    if result.success:
        from application.services.copy_trading import schedule_copy
        schedule_copy(user_id, order, source)
    return result
