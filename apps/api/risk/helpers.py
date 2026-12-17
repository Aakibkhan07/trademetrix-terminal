import logging
from datetime import datetime, timedelta, timezone

from application.interfaces.broker_oauth import EXECUTION
from core.db import get_supabase
from core.safe_query import async_safe_execute, async_safe_single

logger = logging.getLogger(__name__)


async def compute_daily_pnl_fifo(user_id: str, broker: str | None = None) -> float:
    try:
        IST = timezone(timedelta(hours=5, minutes=30))
        today_start = datetime.now(IST).replace(hour=0, minute=0, second=0, microsecond=0).isoformat()
        supabase = get_supabase()
        query = (supabase.table("orders")
                 .select("symbol, side, quantity, filled_quantity, average_price, created_at")
                 .eq("user_id", user_id)
                 .eq("status", "FILLED")
                 .gte("created_at", today_start)
                 .order("created_at"))
        if broker:
            query = query.eq("broker", broker)
        filled = await async_safe_execute(query)
        if not filled:
            return 0.0

        sell_symbols = {o["symbol"] for o in filled if o["side"] == "SELL"}
        historical: dict[str, list[dict]] = {}
        if sell_symbols:
            hist_all = await async_safe_execute(
                supabase.table("orders")
                .select("symbol, quantity, filled_quantity, average_price")
                .eq("user_id", user_id)
                .in_("symbol", sorted(sell_symbols))
                .eq("side", "BUY")
                .eq("status", "FILLED")
                .lt("created_at", today_start)
                .order("created_at")
            ) or []
            for h in hist_all:
                historical.setdefault(h.get("symbol", ""), []).append(h)

        pnl = 0.0
        buy_queue: dict[str, list[list[float]]] = {}

        for o in filled:
            sym = o["symbol"]
            qty = float(o.get("filled_quantity") if o.get("filled_quantity") is not None else o.get("quantity") or 0)
            price = float(o.get("average_price") or 0)
            if qty <= 0:
                continue

            if o["side"] == "BUY":
                buy_queue.setdefault(sym, []).append([qty, price])
            else:
                rem = qty
                queue = buy_queue.setdefault(sym, [])
                while rem > 0 and queue:
                    bqty, bprice = queue[0]
                    used = min(rem, bqty)
                    pnl += used * (price - bprice)
                    rem -= used
                    queue[0][0] -= used
                    if queue[0][0] <= 1e-8:
                        queue.pop(0)
                if rem > 0:
                    for h in historical.get(sym, []):
                        if rem <= 0:
                            break
                        hqty = float(h.get("filled_quantity") or h.get("quantity") or 0)
                        hprice = float(h.get("average_price") or 0)
                        if hqty > 0:
                            used = min(rem, hqty)
                            pnl += used * (price - hprice)
                            rem -= used
        return pnl
    except Exception as e:
        logger.warning("FIFO PnL computation failed for user=%s: %s", user_id, e)
        return 0.0


async def get_current_exposure(user_id: str) -> float:
    try:
        supabase = get_supabase()
        rows = await async_safe_execute(
            supabase.table("positions_snapshot")
            .select("quantity, average_buy_price").eq("user_id", user_id)
        )
        if not rows:
            return 0.0
        return sum(abs(r.get("quantity", 0)) * r.get("average_buy_price", 0) for r in rows)
    except Exception as e:
        logger.warning("Exposure calc failed for user=%s: %s", user_id, e)
        return 0.0


async def get_current_capital_usage(user_id: str) -> float:
    return await get_current_exposure(user_id)


async def get_open_position_count(user_id: str) -> int:
    try:
        supabase = get_supabase()
        rows = await async_safe_execute(
            supabase.table("positions_snapshot")
            .select("quantity").eq("user_id", user_id)
        )
        if not rows:
            return 0
        return len([r for r in rows if r.get("quantity", 0) != 0])
    except Exception as e:
        logger.warning("Open position count failed for user=%s: %s", user_id, e)
        return 0


async def get_drawdown(user_id: str, initial_capital: float = 100000.0) -> float:
    try:
        supabase = get_supabase()

        realized_rows = await async_safe_execute(
            supabase.table("orders")
            .select("symbol, side, quantity, filled_quantity, average_price, created_at")
            .eq("user_id", user_id)
            .eq("status", "FILLED")
            .order("created_at")
        )

        running_pnl = 0.0
        peak_equity = initial_capital
        if realized_rows:
            buy_queue: dict[str, list[list[float]]] = {}
            current_pnl = 0.0
            for o in realized_rows:
                sym = o["symbol"]
                qty = float(o.get("filled_quantity") or o.get("quantity") or 0)
                price = float(o.get("average_price") or 0)
                if qty <= 0:
                    continue
                if o["side"] == "BUY":
                    buy_queue.setdefault(sym, []).append([qty, price])
                else:
                    rem = qty
                    queue = buy_queue.setdefault(sym, [])
                    while rem > 0 and queue:
                        bqty, bprice = queue[0]
                        used = min(rem, bqty)
                        current_pnl += used * (price - bprice)
                        rem -= used
                        queue[0][0] -= used
                        if queue[0][0] <= 1e-8:
                            queue.pop(0)
            running_pnl = current_pnl

        pos_rows = await async_safe_execute(
            supabase.table("positions_snapshot")
            .select("quantity, average_buy_price, last_price, unrealised_pnl")
            .eq("user_id", user_id)
        )
        unrealized_pnl = 0.0
        if pos_rows:
            for p in pos_rows:
                unrealized_pnl += float(p.get("unrealised_pnl", 0))

        current_equity = initial_capital + running_pnl + unrealized_pnl

        row = await async_safe_single(
            supabase.table("risk_settings")
            .select("max_drawdown_pct")
            .eq("user_id", user_id)
        )
        if row:
            stored_peak = float(row.get("max_drawdown_pct", 0))
            peak_equity = max(peak_equity, stored_peak) if stored_peak > 0 else peak_equity

        if current_equity > peak_equity:
            peak_equity = current_equity

        if peak_equity <= 0:
            return 0.0
        dd = max(0.0, (peak_equity - current_equity) / peak_equity * 100)
        return dd
    except Exception as e:
        logger.warning("Drawdown calc failed for user=%s: %s", user_id, e)
        return 0.0


async def get_active_broker(user_id: str, *, role: str = EXECUTION) -> str | None:
    """The tenant's active broker for one role.

    Role-scoped on purpose. This function feeds order routing, position reads and risk
    config, so an unscoped "is_active, limit 1" query would be able to answer with a
    market-data broker — and orders would be sent to a broker chosen for its prices.

    The filter is covered by `tests/test_broker_credential_roles.py`, which asserts on
    the query that reaches the database rather than on this signature.
    """
    try:
        supabase = get_supabase()
        rows = await async_safe_execute(
            supabase.table("broker_credentials")
            .select("broker")
            .eq("user_id", user_id)
            .eq("role", role)
            .eq("is_active", True)
            .limit(1)
        )
        if rows:
            return rows[0]["broker"]
        return None
    except Exception as e:
        logger.warning("Active broker lookup failed for user=%s: %s", user_id, e)
        return None


async def open_quantity(user_id: str, symbol: str, broker: str | None = None) -> int:
    """Net filled quantity the user holds in ``symbol`` (buys minus sells), across days.

    Used to tell an order that closes or reduces a position from one that opens risk.
    """
    try:
        supabase = get_supabase()
        query = (
            supabase.table("orders")
            .select("side, quantity, filled_quantity")
            .eq("user_id", user_id)
            .eq("symbol", symbol)
            .eq("status", "FILLED")
        )
        if broker:
            query = query.eq("broker", broker)
        rows = await async_safe_execute(query) or []
    except Exception as e:  # noqa: BLE001 - an unknown position is treated as no position
        logger.warning("Open quantity lookup failed for user=%s symbol=%s: %s", user_id, symbol, e)
        return 0
    net = 0
    for r in rows:
        qty = int(r.get("filled_quantity") or r.get("quantity") or 0)
        net += qty if str(r.get("side", "")).upper() == "BUY" else -qty
    return net


def reduces_position(side: str, quantity: int, open_qty: int) -> bool:
    """True when an order only closes or shrinks an existing position."""
    if quantity <= 0:
        return False
    side = side.upper()
    if side == "SELL":
        return open_qty > 0 and quantity <= open_qty
    if side == "BUY":
        return open_qty < 0 and quantity <= -open_qty
    return False
