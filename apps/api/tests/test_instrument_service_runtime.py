"""InstrumentService runs for real here (the buyer-strategy tests mock it).

On Dec 16 2026 every buyer strategy failed on_start with "name 'STRIKE_INTERVALS' is
not defined": the module used names it never imported, and the mocks hid it.
"""
from datetime import UTC, date, datetime, timedelta
from unittest.mock import AsyncMock, patch

import pytest

from market.instrument_service import instrument_service


def test_strike_step_uses_the_shared_intervals():
    assert instrument_service.strike_step("NIFTY") == 50
    assert instrument_service.strike_step("sensex") == 100


def _code(d: date) -> str:
    return d.strftime("%d%b").upper()


@pytest.mark.asyncio
async def test_nearest_weekly_skips_an_expiry_that_already_passed():
    today = datetime.now(UTC).date()
    yesterday, nxt = today - timedelta(days=1), today + timedelta(days=6)
    with patch("market.instrument_service.option_chain_engine.get_expiries",
               AsyncMock(return_value=[_code(yesterday), _code(nxt)])):
        got = await instrument_service.nearest_weekly_expiry("NIFTY")
    assert got == nxt.strftime("%d%b%Y").upper()


@pytest.mark.asyncio
async def test_nearest_weekly_falls_back_to_the_calendar_without_a_chain():
    with patch("market.instrument_service.option_chain_engine.get_expiries", AsyncMock(return_value=[])):
        got = await instrument_service.nearest_weekly_expiry("SENSEX")
    assert datetime.strptime(got, "%d%b%Y").date() >= datetime.now(UTC).date()
