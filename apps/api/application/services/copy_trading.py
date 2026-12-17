"""Copy the admin's manual paper trades into every follower's paper account.

When the admin (a profile with an admin role) places a manual paper order, or the
3:20 PM square-off closes one, each follower gets the same order in their own paper
account:

* An order that opens or adds to the admin's position opens the same position for
  each follower, at ``quantity x multiplier``.
* An order that closes or shrinks the admin's position closes the follower's own
  position in that symbol, never more than the follower holds. A follower who
  holds nothing there gets nothing.

Followers are every non-admin user, unless ``copy_trading_settings.enabled`` is
false for them. Copied orders carry ``source="copy_trade"``, so they get the same
automatic stop-loss and target as any filled order (``oms.manager``), and they
are never copied again. Bracket exits (``exit_sl`` / ``exit_target``) are not
copied: each follower's own bracket fires at their own prices.

Paper only. A copied order is always a paper order.
"""

from __future__ import annotations

import asyncio
import logging
import time

from core.db import get_supabase
from core.models import NormalizedOrder, OrderStatus
from core.safe_query import async_safe_execute, async_safe_single
from risk.helpers import open_quantity, reduces_position

logger = logging.getLogger(__name__)

SOURCE = "copy_trade"
#: Sources whose fills are copied. Bracket exits are left to each follower's own bracket.
COPY_SOURCES = frozenset({"manual", "squareoff"})
LEADER_ROLES = frozenset({"admin", "super_admin"})
_LEADER_TTL_SEC = 300.0

_leader_cache: dict[str, tuple[float, bool]] = {}
_tasks: set[asyncio.Task] = set()


async def is_leader(user_id: str) -> bool:
    now = time.monotonic()
    hit = _leader_cache.get(user_id)
    if hit and now - hit[0] < _LEADER_TTL_SEC:
        return hit[1]
    row = await async_safe_single(
        get_supabase().table("profiles").select("role, is_admin").eq("id", user_id)
    ) or {}
    leader = bool(row.get("is_admin")) or str(row.get("role") or "") in LEADER_ROLES
    _leader_cache[user_id] = (now, leader)
    return leader


async def followers(leader_id: str) -> list[dict]:
    """Every non-admin user with copy trading on, with their quantity multiplier."""
    supabase = get_supabase()
    profiles = await async_safe_execute(
        supabase.table("profiles").select("id, role, is_admin")
    ) or []
    settings = await async_safe_execute(
        supabase.table("copy_trading_settings").select("user_id, enabled, multiplier")
    ) or []
    by_user = {s["user_id"]: s for s in settings if s.get("user_id")}
    out = []
    for p in profiles:
        uid = p.get("id")
        if not uid or uid == leader_id:
            continue
        if p.get("is_admin") or str(p.get("role") or "") in LEADER_ROLES:
            continue
        s = by_user.get(uid) or {}
        if s.get("enabled") is False:
            continue
        mult = int(s.get("multiplier") or 1)
        if mult < 1:
            continue
        out.append({"user_id": uid, "multiplier": mult})
    return out


def _signed(side: str, qty: int) -> int:
    return qty if side.upper() == "BUY" else -qty


def _copy_of(order: NormalizedOrder, quantity: int) -> NormalizedOrder:
    return NormalizedOrder(
        symbol=order.symbol,
        exchange=order.exchange,
        side=order.side,
        order_type=order.order_type,
        product=order.product,
        quantity=quantity,
        price=order.price if getattr(order.order_type, "value", "") == "LIMIT" else 0.0,
        trigger_price=order.trigger_price,
        instrument_type=order.instrument_type,
        strike_price=order.strike_price,
        expiry_date=order.expiry_date,
        option_type=order.option_type,
        is_paper=True,
        source=SOURCE,
        reason="Copied from admin trade",
    )


async def copy_to_followers(leader_id: str, order: NormalizedOrder) -> list[dict]:
    """Place the leader's filled ``order`` for each follower. Returns what was sent."""
    from engine.gate import execute_order

    side = getattr(order.side, "value", str(order.side))
    qty = int(order.filled_quantity or order.quantity or 0)
    if qty <= 0 or not order.symbol:
        return []

    leader_after = await open_quantity(leader_id, order.symbol, "paper")
    leader_before = leader_after - _signed(side, qty)
    is_exit = reduces_position(side, qty, leader_before)

    sent: list[dict] = []

    async def one(f: dict) -> None:
        uid = f["user_id"]
        want = qty * f["multiplier"]
        if is_exit:
            held = await open_quantity(uid, order.symbol, "paper")
            held_on_side = held if side.upper() == "SELL" else -held
            want = min(want, max(held_on_side, 0))
            if want <= 0:
                return
        try:
            result = await execute_order(uid, _copy_of(order, want), source=SOURCE)
            sent.append({"user_id": uid, "quantity": want, "status": result.status, "message": result.message})
        except Exception as e:  # noqa: BLE001 - one follower's failure must not stop the rest
            logger.error("Copy trade failed for %s %s: %s", uid, order.symbol, e)
            sent.append({"user_id": uid, "quantity": want, "status": "error", "message": str(e)})

    await asyncio.gather(*(one(f) for f in await followers(leader_id)))
    logger.info(
        "Copy trade %s %s %s x%d (%s) to %d followers: %s",
        leader_id, side, order.symbol, qty, "exit" if is_exit else "entry", len(sent),
        ", ".join(f"{s['user_id'][:8]}={s['status']}" for s in sent),
    )
    return sent


def schedule_copy(leader_id: str, order: NormalizedOrder, source: str) -> None:
    """Copy in the background so the admin's own order returns at once."""
    if source not in COPY_SOURCES or not order.is_paper:
        return
    if order.status not in (OrderStatus.FILLED, OrderStatus.PARTIALLY_FILLED):
        return

    async def run() -> None:
        try:
            if await is_leader(leader_id):
                await copy_to_followers(leader_id, order)
        except Exception as e:  # noqa: BLE001
            logger.error("Copy trade scheduling failed for %s: %s", leader_id, e)

    task = asyncio.create_task(run())
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
