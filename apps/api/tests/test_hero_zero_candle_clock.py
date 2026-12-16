"""Hero Zero reads the expiry day and its entry window from the candle, not the wall clock.

With the wall clock, a backtest never met an expiry day or the 09:00-11:59 entry
window, so Hero Zero showed 0 trades over any period.
"""
from datetime import date, datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock

import pytest

from core.models import Candle, Exchange


def _live():
    live = MagicMock()
    live.lot_size.return_value = 65
    live.strike_step.return_value = 50
    live.option_symbol.side_effect = lambda i, e, k, t: f"NSE:{i}{e}{int(k)}{t}"
    live.option_ltp = AsyncMock(side_effect=AssertionError("live chain must not be called"))
    live.iv_percentile.return_value = None
    return live


def test_expiry_day_is_taken_from_the_given_date():
    from strategies.hero_zero import HeroZero

    nifty = HeroZero({"strategy_id": "t", "index": "NIFTY", "backtest_mode": True})
    sensex = HeroZero({"strategy_id": "t", "index": "SENSEX", "backtest_mode": True})
    assert nifty._check_expiry_day(date(2026, 12, 15)) is True      # Tuesday
    assert nifty._check_expiry_day(date(2026, 12, 17)) is False
    assert sensex._check_expiry_day(date(2026, 12, 17)) is True     # Thursday
    assert sensex._check_expiry_day(date(2026, 12, 15)) is False


@pytest.mark.asyncio
async def test_backtest_trades_on_an_expiry_day_whatever_the_wall_clock(monkeypatch):
    import strategies.buyer_backtest as bb

    monkeypatch.setattr("market.instrument_service.instrument_service", _live())
    eng = bb.BuyerBacktestEngine(
        "hero_zero",
        {"strategy_id": "bt-hz", "user_id": "u1", "index": "NIFTY", "capital": 100000,
         "max_outlay_pct": 20.0},
        vix_closes={date(2026, 12, 14): 14.0, date(2026, 12, 15): 14.0},
    )
    eng.instance._riskguard = MagicMock()
    eng.instance._is_kill_switched = AsyncMock(return_value=False)

    # Tuesday 15 Dec 2026 (NIFTY expiry): flat opening range, then a steady rally.
    start = datetime(2026, 12, 15, 3, 45, tzinfo=timezone.utc)  # 09:15 IST
    candles, px = [], 26000.0
    for i in range(30):
        if i >= 6:
            px += 12.0
        ts = start + timedelta(minutes=5 * i)
        candles.append(Candle(symbol="NIFTY", exchange=Exchange.NSE, interval="5m",
                              open=px - 2, high=px + 3, low=px - 3, close=px,
                              volume=1000, timestamp=ts))
    res = await eng.run(candles)
    assert res["total_trades"] >= 1, res
    assert all("CE" in t.get("symbol", "CE") for t in res["trades"])
