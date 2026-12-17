"""With live orders off (the production default), no order reaches a broker."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from core.models import NormalizedOrder
from tests.test_gate import BASE_ORDER


def test_live_orders_default_off():
    from core.config import Settings

    assert Settings().live_orders_enabled is False


@pytest.mark.asyncio
async def test_live_request_is_filled_in_paper_when_live_orders_off(monkeypatch):
    from core.config import settings

    monkeypatch.setattr(settings, "live_orders_enabled", False)
    with (
        patch("engine.gate.async_safe_single") as mock_single,
        patch("engine.gate.async_supabase"),
        patch("engine.gate._resolve_broker") as mock_resolve,
    ):
        mock_single.return_value = None
        mock_risk = MagicMock()
        mock_risk.check_order = AsyncMock(return_value={"allowed": True})
        mock_risk._load_settings = AsyncMock(return_value=MagicMock(is_live=False))
        with patch("engine.gate.RiskGuard", return_value=mock_risk):
            from engine.gate import execute_order

            order = NormalizedOrder(**{**BASE_ORDER, "is_paper": False}, client_order_id="lock_001",
                                    source="tradingview", reason="webhook asks for live")
            await execute_order(user_id="test-user", order=order, source="tradingview")
            assert order.is_paper is True
            assert order.broker == "paper"
            mock_resolve.assert_not_called()
