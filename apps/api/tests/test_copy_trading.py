from unittest.mock import AsyncMock, patch

import pytest

from application.services import copy_trading as ct
from core.models import Exchange, NormalizedOrder, OrderResult, OrderSide, OrderStatus, OrderType, ProductType


def _order(side: str, qty: int = 1000) -> NormalizedOrder:
    return NormalizedOrder(
        symbol="BSE:SENSEX26D2483600CE", exchange=Exchange.BSE, side=OrderSide(side),
        order_type=OrderType.MARKET, product=ProductType.INTRADAY, quantity=qty,
        filled_quantity=qty, is_paper=True, status=OrderStatus.FILLED, source="manual",
    )


def _run(order, leader_after, follower_held, follower_list):
    sent = []

    async def fake_execute(user_id, o, source):
        sent.append((user_id, o.side.value, o.quantity, source, o.is_paper))
        return OrderResult(success=True, message="ok", status="filled")

    async def fake_open(uid, symbol, broker=None):
        return leader_after if uid == "leader" else follower_held.get(uid, 0)

    return sent, [
        patch.object(ct, "open_quantity", side_effect=fake_open),
        patch.object(ct, "followers", AsyncMock(return_value=follower_list)),
        patch("engine.gate.execute_order", side_effect=fake_execute),
    ]


@pytest.mark.asyncio
async def test_entry_is_copied_with_multiplier():
    sent, patches = _run(_order("BUY"), leader_after=1000, follower_held={},
                         follower_list=[{"user_id": "f1", "multiplier": 1}, {"user_id": "f2", "multiplier": 2}])
    for p in patches:
        p.start()
    try:
        await ct.copy_to_followers("leader", _order("BUY"))
    finally:
        for p in patches:
            p.stop()
    assert sorted(sent) == [("f1", "BUY", 1000, "copy_trade", True), ("f2", "BUY", 2000, "copy_trade", True)]


@pytest.mark.asyncio
async def test_exit_closes_only_what_follower_holds():
    # Leader held 1000 and sold 1000; f1 holds 400, f2 holds nothing.
    sent, patches = _run(_order("SELL"), leader_after=0, follower_held={"f1": 400},
                         follower_list=[{"user_id": "f1", "multiplier": 1}, {"user_id": "f2", "multiplier": 1}])
    for p in patches:
        p.start()
    try:
        await ct.copy_to_followers("leader", _order("SELL"))
    finally:
        for p in patches:
            p.stop()
    assert sent == [("f1", "SELL", 400, "copy_trade", True)]


@pytest.mark.asyncio
async def test_followers_skip_admins_and_disabled():
    profiles = [
        {"id": "leader", "role": "super_admin", "is_admin": False},
        {"id": "a2", "role": "admin", "is_admin": False},
        {"id": "f1", "role": "user", "is_admin": False},
        {"id": "f2", "role": "user", "is_admin": False},
        {"id": "f3", "role": "user", "is_admin": False},
    ]
    settings = [{"user_id": "f2", "enabled": False, "multiplier": 1}, {"user_id": "f3", "enabled": True, "multiplier": 3}]
    with patch.object(ct, "async_safe_execute", AsyncMock(side_effect=[profiles, settings])), patch.object(ct, "get_supabase"):
        out = await ct.followers("leader")
    assert out == [{"user_id": "f1", "multiplier": 1}, {"user_id": "f3", "multiplier": 3}]


def test_copied_orders_are_not_copied_again():
    assert ct.SOURCE not in ct.COPY_SOURCES
    assert "exit_sl" not in ct.COPY_SOURCES and "exit_target" not in ct.COPY_SOURCES
