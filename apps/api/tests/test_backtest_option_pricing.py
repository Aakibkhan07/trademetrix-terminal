"""Buyer backtests price options from the replayed index and India VIX, not the live chain."""
from datetime import date, datetime
from unittest.mock import AsyncMock, MagicMock

import pytest

from strategies.backtest_pricing import IST, BacktestInstruments, black_scholes, weekly_expiry_for


def _live():
    live = MagicMock()
    live.lot_size.return_value = 65
    live.strike_step.return_value = 50
    live.option_symbol.side_effect = lambda i, e, k, t: f"{i}{e}{int(k)}{t}"
    live.option_ltp = AsyncMock(side_effect=AssertionError("live chain must not be called"))
    return live


def test_black_scholes_put_call_parity() -> None:
    s, k, t, r, v = 26000.0, 26000.0, 5 / 365, 0.065, 0.13
    c = black_scholes(s, k, t, r, v, "CE")
    p = black_scholes(s, k, t, r, v, "PE")
    import math
    assert abs((c - p) - (s - k * math.exp(-r * t))) < 1e-6
    assert 100 < c < 250  # ATM Nifty weekly with 5 days left


def test_weekly_expiry_rules() -> None:
    tue = datetime(2026, 12, 15, 10, 0, tzinfo=IST)  # Tuesday
    assert weekly_expiry_for("NIFTY", tue) == date(2026, 12, 15)
    assert weekly_expiry_for("NIFTY", tue.replace(hour=15, minute=45)) == date(2026, 12, 22)
    assert weekly_expiry_for("SENSEX", tue) == date(2026, 12, 17)  # Thursday


@pytest.mark.asyncio
async def test_prices_follow_spot_and_use_previous_day_vix() -> None:
    bt = BacktestInstruments(_live(), {date(2026, 12, 4): 20.0, date(2026, 12, 7): 10.0})
    bt.set_clock(datetime(2026, 12, 7, 9, 45, tzinfo=IST), 26000.0)  # Monday
    exp = await bt.nearest_weekly_expiry("NIFTY")
    assert exp == "08DEC2026"
    assert await bt.option_iv("NIFTY", exp, 26000, "CE") == 20.0  # Friday's close, not Monday's
    p1 = await bt.option_ltp("NIFTY", exp, 26000, "CE")
    bt.set_clock(datetime(2026, 12, 7, 10, 30, tzinfo=IST), 26100.0)
    p2 = await bt.option_ltp("NIFTY", exp, 26000, "CE")
    assert p2 > p1 > 0
    assert round(p1 / 0.05) * 0.05 == pytest.approx(p1)


@pytest.mark.asyncio
async def test_backtest_engine_never_touches_the_live_chain(monkeypatch) -> None:
    import strategies.buyer_backtest as bb
    from core.models import Candle, Exchange

    live = _live()
    monkeypatch.setattr("market.instrument_service.instrument_service", live)
    eng = bb.BuyerBacktestEngine("momentum_breakout_buyer", {"strategy_id": "bt", "user_id": "u1",
                                                             "index": "NIFTY", "capital": 100000})
    assert eng.instance._instr is eng.pricer
    eng.instance._riskguard = MagicMock()
    eng.instance._is_kill_switched = AsyncMock(return_value=False)
    candle = Candle(symbol="NIFTY", exchange=Exchange.NSE, interval="5m", open=1, high=1, low=1,
                    close=26050.0, volume=1, timestamp=datetime(2026, 12, 8, 4, 0))
    eng.instance._roll_day_if_needed = MagicMock()
    eng.instance._on_15m = AsyncMock(return_value=None)
    await eng.instance.on_candle(candle)
    assert eng.pricer.spot == 26050.0
    price = await eng.instance._instr.option_ltp("NIFTY", "09DEC2026", 26000, "CE")
    assert price > 50
    live.option_ltp.assert_not_called()


@pytest.mark.asyncio
async def test_backtest_mode_skips_kill_switch_cache_and_alerts(monkeypatch) -> None:
    import strategies.buyer_base as base
    from strategies.momentum_buyer import MomentumBreakoutBuyer

    s = MomentumBreakoutBuyer({"strategy_id": "bt", "user_id": "u1", "index": "NIFTY", "backtest_mode": True})
    cache = MagicMock()
    cache.set = AsyncMock(side_effect=AssertionError("no cache writes in a backtest"))
    monkeypatch.setattr(base, "cache", cache)
    tg = AsyncMock(side_effect=AssertionError("no alerts in a backtest"))
    monkeypatch.setattr(base, "send_telegram_alert", tg)
    s._today_str = "20261208"
    s._riskguard = MagicMock(get_kill_switch_status=AsyncMock(side_effect=AssertionError("no DB")))
    assert await s._is_kill_switched() is False
    await s._persist()
    await s._send_radar_alert("x")


def test_backtest_counts_each_trade_once() -> None:
    from strategies.momentum_buyer import MomentumBreakoutBuyer

    s = MomentumBreakoutBuyer({"strategy_id": "bt", "user_id": "u1", "index": "NIFTY", "backtest_mode": True})
    s._record_backtest_trade("NSE:NIFTY26D0826100CE", "BUY", 65, "entry", premium=36.85)
    s._record_backtest_trade("NSE:NIFTY26D0826100CE", "SELL", 65, "stop_loss", premium=21.0)
    s._record_backtest_trade("NSE:NIFTY26D0826200CE", "BUY", 65, "entry", premium=30.0)
    s._record_backtest_trade("NSE:NIFTY26D0826200CE", "SELL", 65, "target", premium=40.0)
    r = s.get_backtest_results()
    assert r["total_trades"] == 2
    assert r["winning_trades"] == 1
    assert r["losing_trades"] == 1
    assert r["win_rate"] == 50.0
