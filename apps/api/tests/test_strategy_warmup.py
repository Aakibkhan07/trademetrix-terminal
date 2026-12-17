from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import pytest

from core.models import Candle, Exchange
from engine import buyer_strategy_runner as runner


def _candle(ts: datetime, close: float = 100.0) -> dict:
    return {
        "symbol": "NSE:NIFTY50-INDEX", "exchange": "NSE", "interval": "15m",
        "open": close, "high": close + 1, "low": close - 1, "close": close,
        "volume": 0, "timestamp": ts.isoformat(), "oi": 0,
    }


def test_completed_candles_drops_the_forming_candle_and_sorts():
    now = datetime(2026, 12, 18, 5, 0, 30, tzinfo=timezone.utc)
    rows = [
        _candle(now - timedelta(minutes=10)),  # still forming
        _candle(now - timedelta(minutes=30), 101),
        _candle(now - timedelta(minutes=45), 100),
        {"bad": "row"},
    ]
    out = runner.completed_candles(rows, now)
    assert [c.close for c in out] == [100, 101]


@pytest.mark.asyncio
async def test_trend_rider_warm_up_fills_indicator_history():
    from strategies.trend_rider_buyer import TrendRiderBuyer

    s = TrendRiderBuyer({"index": "NIFTY", "strategy_id": "t"})
    base = datetime(2026, 12, 17, 3, 45, tzinfo=timezone.utc)
    candles = [
        Candle(symbol="NIFTY", exchange=Exchange.NSE, interval="15m", open=1, high=2, low=0.5,
               close=1.5, volume=0, timestamp=base + timedelta(minutes=15 * i))
        for i in range(80)
    ]
    taken = await s.warm_up(candles)
    assert taken == 60
    assert len(s._candles) == 60 and s._has_indicators()
    assert s.pos is None


@pytest.mark.asyncio
async def test_signal_buyer_warm_up_never_places_orders():
    from strategies.signal_option_buyer import SignalOptionBuyer

    s = SignalOptionBuyer({"index": "NIFTY", "strategy_id": "sig", "signal_key": "rsi_mean_reversion"})
    s._signal.on_candle = AsyncMock(return_value=None)
    s._place_order = AsyncMock()
    base = datetime(2026, 12, 17, 3, 45, tzinfo=timezone.utc)
    candles = [
        Candle(symbol="NIFTY", exchange=Exchange.NSE, interval="15m", open=1, high=2, low=0.5,
               close=1.5, volume=0, timestamp=base + timedelta(minutes=15 * i))
        for i in range(10)
    ]
    assert await s.warm_up(candles) == 10
    assert s._signal.on_candle.await_count == 10
    s._place_order.assert_not_called()
    assert s.pos is None


@pytest.mark.asyncio
async def test_runner_warm_up_survives_a_history_failure():
    class Dummy:
        warm_up = AsyncMock()

    with patch("market.historical.historical_engine.get_historical", AsyncMock(side_effect=RuntimeError("down"))):
        await runner._warm_up(Dummy(), "x", "NIFTY", {})
    Dummy.warm_up.assert_not_called()


@pytest.mark.asyncio
async def test_momentum_enters_on_breakout_when_the_live_feed_has_no_volume():
    from strategies.momentum_buyer import MomentumBreakoutBuyer

    s = MomentumBreakoutBuyer({"index": "NIFTY", "strategy_id": "m"})
    s.or_high, s.or_low = 100.0, 90.0
    s.vols = [0, 0, 0]
    s._enter = AsyncMock()
    bar = Candle(symbol="NIFTY", exchange=Exchange.NSE, interval="15m", open=100, high=106,
                 low=99, close=105, volume=0, timestamp=datetime(2026, 12, 17, 5, 0, tzinfo=timezone.utc))
    await s._check_entry(bar)
    s._enter.assert_awaited_once_with("CE", 105)


@pytest.mark.asyncio
async def test_momentum_still_checks_volume_when_volume_exists():
    from strategies.momentum_buyer import MomentumBreakoutBuyer

    s = MomentumBreakoutBuyer({"index": "NIFTY", "strategy_id": "m"})
    s.or_high, s.or_low = 100.0, 90.0
    s.vols = [1000, 1000, 1000]
    s._enter = AsyncMock()
    bar = Candle(symbol="NIFTY", exchange=Exchange.NSE, interval="15m", open=100, high=106,
                 low=99, close=105, volume=500, timestamp=datetime(2026, 12, 17, 5, 0, tzinfo=timezone.utc))
    await s._check_entry(bar)
    s._enter.assert_not_called()
