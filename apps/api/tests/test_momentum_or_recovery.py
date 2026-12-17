"""A restart that loses the 09:15 candle rebuilds the opening range from history."""
from datetime import date, datetime, time, timedelta, timezone
from unittest.mock import AsyncMock, patch

import pytest

from core.models import Candle
from engine.buyer_strategy_runner import AUTO_CONFIGS
from strategies.buyer_base import Phase
from strategies.momentum_buyer import MomentumBreakoutBuyer, opening_range_from_history

IST = timezone(timedelta(hours=5, minutes=30))


def _row(h, m, high, low, day=17):
    return {"timestamp": datetime(2026, 12, day, h, m, tzinfo=IST).isoformat(), "high": high, "low": low}


def test_range_uses_only_todays_opening_candles():
    rows = [
        _row(9, 15, 25600, 25540), _row(9, 20, 25620, 25560), _row(9, 25, 25610, 25530),
        _row(9, 30, 25700, 25500),           # after the range
        _row(9, 15, 26000, 25000, day=16),   # yesterday
    ]
    assert opening_range_from_history(rows, date(2026, 12, 17), time(9, 15), time(9, 30)) == (25620, 25530)


@pytest.mark.asyncio
async def test_restart_after_the_range_rebuilds_it_and_arms():
    cfg = dict(AUTO_CONFIGS["B1-momentum"])
    s = MomentumBreakoutBuyer(cfg)
    s._is_kill_switched = AsyncMock(return_value=False)
    s._persist = AsyncMock()
    rows = [_row(9, 15, 25600, 25540), _row(9, 20, 25620, 25560), _row(9, 25, 25610, 25530)]
    bar = Candle(symbol="NSE:NIFTY50-INDEX", exchange="NSE", interval="15m",
                 open=25600, high=25650, low=25590, close=25640, volume=1000,
                 timestamp=datetime(2026, 12, 17, 9, 30, tzinfo=IST))
    today = datetime.now(IST).date()
    rows = [{**r, "timestamp": r["timestamp"].replace("2026-12-17", today.isoformat())} for r in rows]
    bar.timestamp = bar.timestamp.replace(year=today.year, month=today.month, day=today.day)
    with patch("market.historical.historical_engine.get_historical", new=AsyncMock(return_value=rows)):
        await s._on_15m(bar)
    assert s.phase == Phase.ARMED
    assert (s.or_high, s.or_low) == (25620, 25530)
