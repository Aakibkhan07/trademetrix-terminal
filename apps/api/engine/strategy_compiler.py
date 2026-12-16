"""Compiles user-created visual strategies into ExecutionPlan for the existing pipeline."""

import logging
from datetime import UTC, date, datetime, time, timedelta

from core.models import (
    Exchange, ExecutionPlan, InstrumentType, LegExpiry, LegOptionType,
    LegPosition, LegSegment, NormalizedOrder, OptionType, OrderSide,
    OrderType, ProductType, StrikeCriteria, UserStrategy,
    UserStrategyLeg,
)

logger = logging.getLogger(__name__)

from core.constants import STRIKE_INTERVALS as CORE_STRIKE_INTERVALS, WEEKLY_EXPIRY_MAP as CORE_WEEKLY_EXPIRY
from market import fyers_symbols
from market.instruments import resolve_lot_size

STRIKE_INTERVALS: dict[str, int] = dict(CORE_STRIKE_INTERVALS)
WEEKDAY_EXPIRY: dict[str, int] = dict(CORE_WEEKLY_EXPIRY)

MAX_LOTS: int = 10
MARKET_OPEN = time(9, 15)
MARKET_CLOSE = time(15, 30)


# ── Validation ──

class ValidationError(Exception):
    def __init__(self, message: str, field: str = ""):
        self.message = message
        self.field = field
        super().__init__(message)


def validate_user_strategy(strategy: UserStrategy) -> None:
    if not strategy.name or len(strategy.name.strip()) == 0:
        raise ValidationError("Strategy name is required", "name")

    if not strategy.legs:
        raise ValidationError("At least one leg is required", "legs")

    if len(strategy.legs) > 6:
        raise ValidationError("Maximum 6 legs allowed", "legs")

    for leg in strategy.legs:
        if leg.lots < 1:
            raise ValidationError(f"Leg {leg.leg_order}: lots must be >= 1", f"legs.{leg.leg_order}.lots")
        if leg.lots > MAX_LOTS:
            raise ValidationError(f"Leg {leg.leg_order}: lots cannot exceed {MAX_LOTS}", f"legs.{leg.leg_order}.lots")

        if leg.segment == LegSegment.options and not leg.option_type:
            raise ValidationError(f"Leg {leg.leg_order}: option_type is required for options segment", f"legs.{leg.leg_order}.option_type")

        if leg.segment == LegSegment.futures and leg.option_type:
            raise ValidationError(f"Leg {leg.leg_order}: option_type must be null for futures segment", f"legs.{leg.leg_order}.option_type")

        _validate_strike_criteria(leg)

    # Parse and validate entry/exit times
    try:
        entry = time.fromisoformat(strategy.entry_time)
    except (ValueError, TypeError):
        raise ValidationError("entry_time must be in HH:MM format (24h)", "entry_time")

    try:
        exit_ = time.fromisoformat(strategy.exit_time)
    except (ValueError, TypeError):
        raise ValidationError("exit_time must be in HH:MM format (24h)", "exit_time")

    if entry >= exit_:
        raise ValidationError("entry_time must be before exit_time", "exit_time")

    if entry < MARKET_OPEN or entry > MARKET_CLOSE:
        raise ValidationError("entry_time must be between 09:15 and 15:30 IST", "entry_time")

    if exit_ < MARKET_OPEN or exit_ > MARKET_CLOSE:
        raise ValidationError("exit_time must be between 09:15 and 15:30 IST", "exit_time")

    if not strategy.days_of_week:
        raise ValidationError("At least one trading day must be selected", "days_of_week")

    for d in strategy.days_of_week:
        if d < 0 or d > 6:
            raise ValidationError("days_of_week values must be 0 (Mon) to 6 (Sun)", "days_of_week")


def _validate_strike_criteria(leg: UserStrategyLeg) -> None:
    if leg.segment == LegSegment.futures:
        return

    val = leg.strike_value
    criteria = leg.strike_criteria

    if criteria == StrikeCriteria.atm_offset:
        if val < -20 or val > 20:
            raise ValidationError(f"Leg {leg.leg_order}: atm_offset must be between -20 and +20", f"legs.{leg.leg_order}.strike_value")

    elif criteria == StrikeCriteria.premium_closest:
        if val < 0.05:
            raise ValidationError(f"Leg {leg.leg_order}: premium_closest value must be >= 0.05", f"legs.{leg.leg_order}.strike_value")

    elif criteria == StrikeCriteria.premium_range:
        if val < 0:
            raise ValidationError(f"Leg {leg.leg_order}: premium_range min must be >= 0", f"legs.{leg.leg_order}.strike_value")

    elif criteria == StrikeCriteria.delta:
        if val < 0 or val > 1:
            raise ValidationError(f"Leg {leg.leg_order}: delta must be between 0 and 1", f"legs.{leg.leg_order}.strike_value")


# ── Strike Resolution ──

def resolve_strikes(legs: list[UserStrategyLeg], symbol: str, spot_price: float, option_chain: dict | None = None) -> dict[int, float]:
    """Resolves each leg's strike_criteria into an actual strike price.

    Returns dict mapping leg_order -> strike_price.
    If option_chain is None or empty, simulated values are returned with a warning.
    """
    interval = STRIKE_INTERVALS.get(symbol, 50)
    result: dict[int, float] = {}

    ce_premia = {}
    pe_premia = {}
    ce_deltas = {}
    pe_deltas = {}

    if option_chain:
        strikes_data = option_chain.get("strikes", []) if isinstance(option_chain, dict) else []
        for s in strikes_data:
            strike = s.get("strike", 0)
            ce = s.get("CE", {}) or {}
            pe = s.get("PE", {}) or {}
            # Only real prices count: a strike with no quote must not look like a
            # strike that costs 0, or premium rules would pick it.
            if (ce.get("ltp") or ce.get("premium") or 0) > 0:
                ce_premia[strike] = ce.get("ltp") or ce.get("premium")
            if (pe.get("ltp") or pe.get("premium") or 0) > 0:
                pe_premia[strike] = pe.get("ltp") or pe.get("premium")
            if ce.get("delta"):
                ce_deltas[strike] = ce["delta"]
            if pe.get("delta"):
                pe_deltas[strike] = pe["delta"]

    for leg in legs:
        if leg.segment == LegSegment.futures:
            result[leg.leg_order] = spot_price
            continue

        criteria = leg.strike_criteria
        val = leg.strike_value

        if criteria == StrikeCriteria.atm_offset:
            atm = _round_to_strike(spot_price, interval)
            result[leg.leg_order] = atm + int(val) * interval

        elif criteria == StrikeCriteria.premium_closest:
            premia = ce_premia if leg.option_type == LegOptionType.ce else pe_premia
            if premia:
                result[leg.leg_order] = min(premia.keys(), key=lambda s: abs(premia[s] - val))
            else:
                raise ValueError(_NO_PREMIUMS.format(leg=leg.leg_order, symbol=symbol))

        elif criteria == StrikeCriteria.premium_range:
            premia = ce_premia if leg.option_type == LegOptionType.ce else pe_premia
            if premia:
                sorted_strikes = sorted(premia.keys())
                in_range = [s for s in sorted_strikes if premia[s] >= val]
                result[leg.leg_order] = in_range[0] if in_range else sorted_strikes[-1]
            else:
                raise ValueError(_NO_PREMIUMS.format(leg=leg.leg_order, symbol=symbol))

        elif criteria == StrikeCriteria.delta:
            deltas = ce_deltas if leg.option_type == LegOptionType.ce else pe_deltas
            if deltas:
                result[leg.leg_order] = min(deltas.keys(), key=lambda s: abs(deltas[s] - val))
            else:
                raise ValueError(_NO_PREMIUMS.format(leg=leg.leg_order, symbol=symbol))

    return result


#: Premium and delta strike rules need real option prices. Picking a strike for them
#: without prices used to fall back to a made-up offset from ATM, which placed a
#: different contract from the one the user asked for.
_NO_PREMIUMS = (
    "Leg {leg}: premium/delta strike selection needs live option prices for {symbol}. "
    "Connect Fyers and deploy during market hours, or use ATM offset."
)


def _round_to_strike(price: float, interval: int) -> int:
    return round(price / interval) * interval


# ── Expiry Resolution ──

def _listed_expiries(symbol: str, *, option: bool) -> list[date]:
    """Unexpired expiries listed in the Dhan master for ``symbol``, nearest first.

    Empty when the master is not loaded, so callers keep their calendar estimate.
    """
    try:
        from market.dhan_instruments import dhan_instrument_provider
        if not dhan_instrument_provider.is_loaded():
            return []
        raw = dhan_instrument_provider.expiries(symbol.upper(), option=option)
    except Exception as exc:  # noqa: BLE001 - fall back to the calendar estimate
        logger.warning("Listed-expiry lookup failed for %s: %s", symbol, exc)
        return []
    out: list[date] = []
    for text in raw:
        try:
            out.append(date.fromisoformat(text[:10]))
        except ValueError:
            continue
    return sorted(out)


def _pick_listed_expiry(leg: UserStrategyLeg, symbol: str) -> date | None:
    option = leg.segment != LegSegment.futures
    listed = _listed_expiries(symbol, option=option)
    if not listed:
        return None
    if not option:
        return listed[0]  # futures are monthly only: the nearest one trades
    if leg.expiry == LegExpiry.next_weekly:
        return listed[1] if len(listed) > 1 else None
    if leg.expiry == LegExpiry.monthly:
        for i, d in enumerate(listed):
            later_same_month = any(o.year == d.year and o.month == d.month for o in listed[i + 1:])
            if not later_same_month:
                return d
        return None
    return listed[0]


def resolve_expiry_date(leg: UserStrategyLeg, symbol: str) -> date:
    """The leg's real expiry: from the listed contracts when the master is loaded."""
    listed = _pick_listed_expiry(leg, symbol)
    if listed is not None:
        return listed
    return datetime.strptime(resolve_expiry(leg, symbol), "%d%b%Y").date()


def resolve_expiry(leg: UserStrategyLeg, symbol: str) -> str:
    """Resolves the expiry enum to an actual expiry date string (DDMMMYYYY).

    Uses the listed contracts in the Dhan master when it is loaded. The calendar
    estimate below is only a fallback for when no master is available.
    """
    listed = _pick_listed_expiry(leg, symbol)
    if listed is not None:
        return listed.strftime("%d%b%Y").upper()
    today = datetime.now(UTC).date()
    target_wday = WEEKDAY_EXPIRY.get(symbol, 1)  # default Thursday

    if leg.expiry == LegExpiry.weekly:
        days_ahead = (target_wday - today.weekday()) % 7
        if days_ahead <= 0:
            days_ahead += 7
        expiry = today + timedelta(days=days_ahead)

    elif leg.expiry == LegExpiry.next_weekly:
        days_ahead = (target_wday - today.weekday()) % 7
        expiry = today + timedelta(days=days_ahead + 7)

    elif leg.expiry == LegExpiry.monthly:
        if today.day < 20:
            expiry = today.replace(day=20)
        else:
            next_month = today.replace(month=today.month + 1, day=1) if today.month < 12 else today.replace(year=today.year + 1, month=1, day=1)
            expiry = next_month.replace(day=20)
    else:
        expiry = today + timedelta(days=7)

    return expiry.strftime("%d%b%Y").upper()


# ── Per-leg contract checks ──

_PRICE_RULES = (StrikeCriteria.premium_closest, StrikeCriteria.premium_range, StrikeCriteria.delta)


def _check_chain_expiry(leg: UserStrategyLeg, symbol: str, expiry_day: date, option_chain: dict | None) -> None:
    """A premium or delta rule must read prices from the leg's own expiry.

    The chain is fetched for one expiry. A leg on another expiry (next weekly, monthly)
    would otherwise pick its strike from a different series' premiums. The chain says
    which expiry it holds; when it differs from the leg's, refuse instead of guessing.
    """
    if leg.segment != LegSegment.options or leg.strike_criteria not in _PRICE_RULES:
        return
    held = str((option_chain or {}).get("expiry") or "").upper()
    if not held:
        return
    wanted = expiry_day.strftime("%d%b").upper()
    if held != wanted:
        raise ValueError(
            f"Leg {leg.leg_order}: premium/delta strike selection needs {symbol} option prices "
            f"for the {wanted} expiry, but only {held} prices are available. Use ATM offset "
            "for this leg, or the nearest expiry."
        )


def _leg_lot_size(leg: UserStrategyLeg, symbol: str, expiry_day: date, strike: float,
                  is_ce: bool, default: int) -> int:
    """Lot size of the contract this leg will trade.

    Lot sizes can change between series, so a leg on a later expiry is sized from its own
    contract row. The underlying's nearest-contract lot is used only when the exact
    contract cannot be looked up (for example, no instrument master loaded).
    """
    from market.instruments import resolve_future_contract, resolve_option_contract
    try:
        if leg.segment == LegSegment.options:
            inst = resolve_option_contract(symbol, expiry=expiry_day.isoformat(), strike=strike,
                                           option_type="CE" if is_ce else "PE")
        elif leg.segment == LegSegment.futures:
            inst = resolve_future_contract(symbol, expiry=expiry_day.isoformat())
        else:
            inst = None
    except Exception as exc:  # noqa: BLE001 - fall back to the underlying's lot
        logger.warning("Contract lot lookup failed for %s leg %s: %s", symbol, leg.leg_order, exc)
        inst = None
    lot = getattr(inst, "lot_size", None) if inst is not None else None
    return int(lot) if lot else default


# ── Compilation ──

def compile_user_strategy(
    strategy: UserStrategy,
    spot_price: float | None = None,
    option_chain: dict | None = None,
) -> ExecutionPlan:
    """Compiles a UserStrategy into an ExecutionPlan with resolved strikes and NormalizedOrders.

    Args:
        strategy: The validated user strategy with legs.
        spot_price: Current spot price for the index. If None, estimated.
        option_chain: Option chain data for strike resolution. If None, simulated.
        is_simulated: Override simulation flag. Auto-detected if None.

    Returns:
        ExecutionPlan containing NormalizedOrders ready for the pipeline.
    """
    if spot_price is None:
        raise ValueError(f"Cannot compile strategy: spot price required for {strategy.index_symbol}")

    symbol = strategy.index_symbol
    interval = STRIKE_INTERVALS.get(symbol, 50)
    lot_size = resolve_lot_size(symbol)

    if not lot_size:
        # Compiling without an authoritative lot size would either crash on
        # `lots * None` or, worse, size every leg from a hardcoded guess. Refusing
        # to compile is the honest outcome: the plan cannot be built without knowing
        # how big a lot is.
        raise ValueError(
            f"Cannot compile a strategy for {symbol}: no authoritative lot size could be "
            "resolved for this underlying. Instrument metadata must be available before a "
            "strategy can be sized."
        )

    if not option_chain:
        raise ValueError(f"Cannot compile strategy: option chain required for {symbol}")

    resolved_strikes = resolve_strikes(strategy.legs, symbol, spot_price, option_chain)

    orders: list[NormalizedOrder] = []
    for leg in strategy.legs:
        strike_price = resolved_strikes.get(leg.leg_order, spot_price)
        is_ce = leg.option_type == LegOptionType.ce
        expiry_day = resolve_expiry_date(leg, symbol)
        expiry_str = expiry_day.strftime("%d%b%Y").upper()
        is_bse = fyers_symbols.exchange_for(symbol) == "BSE"
        _check_chain_expiry(leg, symbol, expiry_day, option_chain)
        qty = leg.lots * _leg_lot_size(leg, symbol, expiry_day, float(strike_price), is_ce, lot_size)

        # The exchange (Fyers) symbol, so the paper fill engine and the live quote path
        # can price the contract. The old "NIFTY16DEC2026..." form matched no feed.
        if leg.segment == LegSegment.options:
            order_symbol = fyers_symbols.option_symbol(
                symbol, expiry_day, float(strike_price), "CE" if is_ce else "PE")
        elif leg.segment == LegSegment.futures:
            order_symbol = fyers_symbols.future_symbol(symbol, expiry_day)
        else:
            order_symbol = symbol

        order = NormalizedOrder(
            symbol=order_symbol,
            exchange=Exchange.BSE if is_bse else Exchange.NFO,
            side=OrderSide.BUY if leg.position == LegPosition.buy else OrderSide.SELL,
            order_type=OrderType.MARKET,
            product=ProductType.INTRADAY,
            quantity=qty,
            price=0.0,
            strategy_id=strategy.id,
            user_strategy_id=strategy.id,
            source="user_strategy",
            instrument_type=InstrumentType.OPT if leg.segment == LegSegment.options else InstrumentType.FUT,
            strike_price=strike_price if leg.segment == LegSegment.options else None,
            expiry_date=expiry_str if leg.segment == LegSegment.options else None,
            option_type=OptionType.CE if is_ce else (OptionType.PE if leg.option_type == LegOptionType.pe else None),
        )
        orders.append(order)

    return ExecutionPlan(
        orders=orders,
        legs=list(strategy.legs),
        strategy_id=strategy.id,
        total_lots=sum(leg.lots for leg in strategy.legs),
    )



