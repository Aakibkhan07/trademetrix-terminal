"""Server-side runner for user strategies.

Enforces time-based square-off at strategy.exit_time in IST, even when
the user's browser is closed. All generated orders flow through
RiskGuard → gate → execute_order.

Trailing SL evaluation runs on live ticks (via scheduler callback).
"""

import asyncio
import logging
from datetime import UTC, datetime, timedelta, timezone

from core.cache import cache
from core.db import get_supabase
from core.safe_query import async_safe_execute, async_safe_single
from risk.leg_controls import (
    cancel_pending_reentries, handle_square_off,
)

logger = logging.getLogger(__name__)

IST = timezone(timedelta(hours=5, minutes=30))
POLL_INTERVAL = 30
SQUARE_OFF_CHECK_INTERVAL = 60
ACTIVE_STRATEGIES_CACHE_KEY = "user_strategy_runner:active_ids"
LOCK_KEY = "user_strategy_runner:lock"
LOCK_TTL = 10


class UserStrategyRunner:
    def __init__(self):
        self._running = False
        self._poll_task: asyncio.Task | None = None

    async def start(self):
        if self._running:
            return
        self._running = True
        self._poll_task = asyncio.create_task(self._run_loop())
        logger.info("UserStrategyRunner started")

    async def stop(self):
        self._running = False
        if self._poll_task:
            self._poll_task.cancel()
            self._poll_task = None
        logger.info("UserStrategyRunner stopped")

    async def _run_loop(self):
        while self._running:
            try:
                now = datetime.now(IST)
                await self._check_square_off(now)
            except Exception as e:
                logger.exception("UserStrategyRunner loop error: %s", e)
            await asyncio.sleep(SQUARE_OFF_CHECK_INTERVAL)

    async def _check_square_off(self, now: datetime):
        rows = await async_safe_execute(
            get_supabase()
            .table("user_strategies")
            .select("id, user_id, exit_time, days_of_week, underlying_from, strategy_type, name")
            .eq("status", "active")
        )
        if not rows:
            return

        current_dow = now.isoweekday()
        current_time = now.strftime("%H:%M")

        for row in rows:
            strategy_id = row["id"]
            user_id = row["user_id"]
            exit_time = row.get("exit_time", "")
            raw_days = row.get("days_of_week", [1, 2, 3, 4, 5])
            if isinstance(raw_days, str):
                days_of_week = [int(d.strip()) for d in raw_days.replace("[", "").replace("]", "").split(",") if d.strip().isdigit()]
            elif isinstance(raw_days, list):
                days_of_week = [int(d) for d in raw_days]
            else:
                days_of_week = [1, 2, 3, 4, 5]

            if not exit_time or current_dow not in days_of_week:
                continue
            if current_time < exit_time:
                continue
            if not await _mark_squared_off_today(user_id, strategy_id):
                continue

            logger.info(
                "Square-off triggered: strategy=%s user=%s exit_time=%s current=%s",
                strategy_id, user_id, exit_time, current_time,
            )

            legs = await _get_open_legs(strategy_id, user_id)
            if legs:
                results = await handle_square_off(user_id, strategy_id, legs, current_time)
                for r in results:
                    if not r.get("result", {}).get("success", False):
                        logger.warning(
                            "Square-off leg failed: strategy=%s leg=%s reason=%s",
                            strategy_id, r.get("leg_order"), r.get("result", {}).get("reason", ""),
                        )

    async def activate_strategy(self, strategy_id: str):
        logger.info("Activating user strategy runner for id=%s", strategy_id)

    async def deactivate_strategy(self, strategy_id: str, reason: str = ""):
        logger.warning("Deactivating user strategy: id=%s reason=%s", strategy_id, reason)
        row = await async_safe_single(
            get_supabase()
            .table("user_strategies")
            .select("user_id")
            .eq("id", strategy_id)
        )
        if row:
            await cancel_pending_reentries(row["user_id"], strategy_id, reason=reason)


async def _get_open_legs(strategy_id: str, user_id: str = "") -> list[dict]:
    """What this strategy still holds, from its own filled orders.

    This used to rebuild legs from the strategy's settings: strike = ATM-offset x interval
    (so an ATM leg became strike 0, then 24000), on a calendar-guessed expiry, in a symbol
    format no broker uses, and always as a live order. The square-off therefore never
    matched the contract the deploy had bought. The net filled quantity per symbol of the
    strategy's own orders is what is open, in the mode (paper or live) it was opened in.
    """
    query = (
        get_supabase().table("orders")
        .select("symbol, side, quantity, filled_quantity, status, is_paper, user_id")
        .eq("user_strategy_id", strategy_id)
    )
    if user_id:
        query = query.eq("user_id", user_id)
    rows = await async_safe_execute(query)
    return _net_open_legs(rows or [])


def _net_open_legs(rows: list[dict]) -> list[dict]:
    """Net filled quantity per (symbol, mode). Paper and live fills are never netted
    together: a paper buy must not cancel a live sell, and a live remainder must not be
    closed through the paper broker."""
    net: dict[tuple[str, bool], int] = {}
    order: list[tuple[str, bool]] = []
    for row in rows:
        status = str(row.get("status") or "").upper()
        filled = int(row.get("filled_quantity") or 0)
        if filled <= 0 and status == "FILLED":
            filled = int(row.get("quantity") or 0)
        if filled <= 0:
            continue
        symbol = str(row.get("symbol") or "")
        if not symbol:
            continue
        key = (symbol, bool(row.get("is_paper")))
        sign = 1 if str(row.get("side") or "").upper() == "BUY" else -1
        if key not in net:
            order.append(key)
            net[key] = 0
        net[key] += sign * filled
    legs = []
    for i, key in enumerate((k for k in order if net[k] != 0), start=1):
        symbol, is_paper = key
        qty = net[key]
        legs.append({
            "leg_order": i,
            "symbol": symbol,
            "side": "buy" if qty > 0 else "sell",
            "quantity": abs(qty),
            "is_paper": is_paper,
        })
    return legs


async def _mark_squared_off_today(user_id: str, strategy_id: str) -> bool:
    key = f"sqoff:{user_id}:{strategy_id}:{datetime.now(UTC).strftime('%Y%m%d')}"
    return await cache.set_nx(key, True, ttl=86400)


user_strategy_runner = UserStrategyRunner()
