from unittest.mock import AsyncMock, patch

import pytest

from core.models import Exchange, NormalizedOrder, OrderSide, OrderType, ProductType, RiskSettings
from risk.riskguard import RiskGuard


def _order(side: str, qty: int = 1000) -> NormalizedOrder:
    return NormalizedOrder(
        symbol="BSE:SENSEX26D1783600CE",
        exchange=Exchange.BSE,
        side=OrderSide(side),
        order_type=OrderType.MARKET,
        product=ProductType.INTRADAY,
        quantity=qty,
        is_paper=True,
        broker="paper",
    )


def _guard(open_qty: int, daily_pnl: float):
    guard = RiskGuard("u1")
    settings = RiskSettings(user_id="u1", max_daily_loss=100000)
    patches = [
        patch.object(guard, "_load_settings", AsyncMock(return_value=settings)),
        patch.object(guard, "_get_today_pnl", AsyncMock(return_value=daily_pnl)),
        patch("risk.riskguard.open_quantity", AsyncMock(return_value=open_qty)),
        patch("core.cache.cache.get", AsyncMock(return_value=None)),
    ]
    return guard, patches


@pytest.mark.asyncio
async def test_exit_allowed_past_daily_loss():
    guard, patches = _guard(open_qty=1000, daily_pnl=-150000)
    for p in patches:
        p.start()
    try:
        result = await guard.check_order(_order("SELL"))
    finally:
        for p in patches:
            p.stop()
    assert result["allowed"] is True


@pytest.mark.asyncio
async def test_new_entry_still_blocked_past_daily_loss():
    guard, patches = _guard(open_qty=0, daily_pnl=-150000)
    for p in patches:
        p.start()
    try:
        result = await guard.check_order(_order("BUY"))
    finally:
        for p in patches:
            p.stop()
    assert result["allowed"] is False
    assert "daily loss" in result["reason"].lower()


@pytest.mark.asyncio
async def test_kill_switch_still_blocks_exit():
    guard = RiskGuard("u1")
    settings = RiskSettings(user_id="u1", kill_switch_enabled=True)
    with patch.object(guard, "_load_settings", AsyncMock(return_value=settings)), \
         patch("risk.riskguard.open_quantity", AsyncMock(return_value=1000)), \
         patch("core.cache.cache.get", AsyncMock(return_value=None)):
        result = await guard.check_order(_order("SELL"))
    assert result["allowed"] is False
