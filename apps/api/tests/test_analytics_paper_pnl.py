"""During a PAPER run, /analytics/pnl reports the paper account, not the price broker."""
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from core.models import UserProfile


def _user() -> UserProfile:
    return UserProfile(id="u1", email="u1@example.com")


@pytest.mark.asyncio
async def test_daily_pnl_uses_paper_during_a_paper_run():
    from routes.v1_analytics import get_pnl

    daily = AsyncMock(return_value=111968.0)
    with (
        patch("application.services.position_service.paper_run_active", AsyncMock(return_value=True)),
        patch("risk.helpers.get_active_broker", AsyncMock(return_value="fyers")),
        patch("risk.helpers.compute_daily_pnl_fifo", daily),
    ):
        body = await get_pnl(current_user=_user(), period="1d", group_by=None, broker=None)

    daily.assert_awaited_once_with("u1", "paper")
    assert body["broker"] == "paper"


@pytest.mark.asyncio
async def test_weekly_pnl_uses_active_broker_without_a_paper_run():
    from routes.v1_analytics import get_pnl

    pnl = MagicMock()
    pnl.model_dump.return_value = {"realised_pnl": 1.0}
    with (
        patch("application.services.position_service.paper_run_active", AsyncMock(return_value=False)),
        patch("risk.helpers.get_active_broker", AsyncMock(return_value="fyers")),
        patch("portfolio.manager.portfolio_manager.get_pnl", AsyncMock(return_value=pnl)),
    ):
        body = await get_pnl(current_user=_user(), period="1w", group_by=None, broker=None)

    assert body["broker"] == "fyers"


@pytest.mark.asyncio
async def test_paper_run_active_reads_running_paper_runs():
    from application.services import position_service as ps

    with patch.object(ps, "async_safe_single", AsyncMock(return_value={"mode": "PAPER"})), patch.object(ps, "get_supabase"):
        assert await ps.paper_run_active("u1") is True
    with patch.object(ps, "async_safe_single", AsyncMock(return_value=None)), patch.object(ps, "get_supabase"):
        assert await ps.paper_run_active("u1") is False
