"""Strategy research grid, the in/out-of-sample split, and the signal option buyer."""
from datetime import date, datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock

import pytest

from core.models import Candle, Exchange, NormalizedOrder, OrderSide, OrderType, ProductType
from strategies.base import BaseStrategy, SignalResult


def _candles(days: int, per_day: int = 75, start=date(2026, 12, 7), drift: float = 0.0):
    out, px = [], 26000.0
    d = start
    made = 0
    while made < days:
        if d.weekday() < 5:
            t0 = datetime(d.year, d.month, d.day, 3, 45, tzinfo=timezone.utc)
            for i in range(per_day):
                px += drift
                out.append(Candle(symbol="NIFTY", exchange=Exchange.NSE, interval="5m",
                                  open=px - 2, high=px + 3, low=px - 3, close=px,
                                  volume=1000, timestamp=t0 + timedelta(minutes=5 * i)))
            made += 1
        d += timedelta(days=1)
    return out


def test_grid_has_fifty_unique_candidates_on_both_indices():
    from application.services.strategy_research import research_grid
    from strategies import get_strategy

    grid = research_grid()
    assert len(grid) == 50
    assert len({g["strategy_id"] for g in grid}) == 50
    assert {g["index"] for g in grid} == {"NIFTY", "SENSEX"}
    for g in grid:
        get_strategy(g["strategy_key"])
        assert 2.0 <= g["params"].get("rr_target", 2.0) <= 5.0


def test_split_keeps_the_last_third_of_days_untouched():
    from application.services.strategy_research import split_by_days

    first, second = split_by_days(_candles(9))
    assert first and second
    assert max(c.timestamp for c in first) < min(c.timestamp for c in second)
    assert len({c.timestamp.date() for c in second}) == 3


def test_pass_needs_profit_in_both_periods():
    from application.services.strategy_research import passes

    good = {"trades": 10, "win_rate": 50, "return_pct": 5, "profit_factor": 1.5, "max_dd_pct": 3}
    assert passes(good, {**good, "trades": 4})
    assert not passes(good, {**good, "return_pct": -1})
    assert not passes({**good, "profit_factor": 1.1}, good)
    assert not passes(good, {**good, "trades": 2})


class _BuyOnceSignal(BaseStrategy):
    """Says BUY on its 4th analysis candle, nothing else."""

    def __init__(self, config=None):
        super().__init__(config)
        self.n = 0

    async def on_tick(self, tick):
        return None

    async def on_start(self):
        return None

    async def on_stop(self):
        return None

    async def on_candle(self, candle):
        self.n += 1
        if self.n != 4:
            return None
        order = NormalizedOrder(symbol="NIFTY", exchange=Exchange.NSE, side=OrderSide.BUY,
                                order_type=OrderType.MARKET, product=ProductType.INTRADAY, quantity=1)
        return SignalResult(orders=[order], reason="test")


@pytest.mark.asyncio
async def test_signal_buyer_buys_a_call_on_a_buy_signal(monkeypatch):
    import strategies as reg
    import strategies.buyer_backtest as bb

    live = MagicMock()
    live.lot_size.return_value = 65
    live.strike_step.return_value = 50
    live.option_symbol.side_effect = lambda i, e, k, t: f"NSE:{i}{e}{int(k)}{t}"
    live.option_ltp = AsyncMock(side_effect=AssertionError("live chain must not be called"))
    live.iv_percentile.return_value = None
    monkeypatch.setattr("market.instrument_service.instrument_service", live)
    monkeypatch.setitem(reg._strategy_registry, "test_buy_once", _BuyOnceSignal)

    eng = bb.BuyerBacktestEngine(
        "signal_option_buyer",
        {"strategy_id": "bt-sig", "user_id": "u1", "index": "NIFTY", "capital": 100000,
         "signal_key": "test_buy_once", "sl_pct": 15.0, "rr_target": 2.0, "max_outlay_pct": 20.0},
        vix_closes={date(2026, 12, 4): 14.0, date(2026, 12, 7): 14.0},
    )
    eng.instance._riskguard = MagicMock()
    eng.instance._is_kill_switched = AsyncMock(return_value=False)
    res = await eng.run(_candles(1, drift=4.0))
    buys = [t for t in res["trades"] if t["side"] == "BUY"]
    assert len(buys) == 1 and buys[0]["symbol"].endswith("CE")
    assert any(t["side"] == "SELL" for t in res["trades"])  # closed the same day


def test_live_strategies_face_the_same_test():
    from application.services.strategy_research import live_candidates
    from engine.buyer_strategy_runner import AUTO_CONFIGS

    live = live_candidates()
    assert {c["strategy_id"] for c in live} == {f"LIVE-{k}" for k in AUTO_CONFIGS}
    for c in live:
        assert "backtest_mode" not in c["params"] and "user_id" not in c["params"]


@pytest.mark.asyncio
async def test_promoted_strategies_run_in_paper_beside_the_built_in_ones(monkeypatch):
    import engine.buyer_strategy_runner as r

    async def fake_load():
        return {
            "SIG-rsi_mean_reversion-S": r.promoted_config({
                "strategy_id": "SIG-rsi_mean_reversion-S", "strategy_key": "signal_option_buyer",
                "index": "SENSEX", "params": {"signal_key": "rsi_mean_reversion", "sl_pct": 15.0,
                                              "backtest_mode": True, "user_id": "someone-else"},
            }),
        }

    monkeypatch.setattr(r, "load_promoted_configs", fake_load)
    cfgs = await r.built_in_configs()
    assert set(r.AUTO_CONFIGS) <= set(cfgs)
    p = cfgs["SIG-rsi_mean_reversion-S"]
    assert p["backtest_mode"] is False and p["user_id"] == r.DEFAULT_USER_ID
    assert p["index"] == "SENSEX" and p["signal_key"] == "rsi_mean_reversion"


@pytest.mark.asyncio
async def test_unknown_promoted_keys_are_ignored(monkeypatch):
    import engine.buyer_strategy_runner as r

    rows = [{"strategy_id": "X", "strategy_key": "not_a_buyer", "index": "NIFTY", "params": {}},
            {"strategy_id": "Y", "strategy_key": "hero_zero", "index": "NIFTY", "params": {}}]
    client = MagicMock()
    client.table.return_value.select.return_value.eq.return_value.execute.return_value = MagicMock(data=rows)
    monkeypatch.setattr("core.db.get_supabase", lambda: client)
    out = await r.load_promoted_configs()
    assert set(out) == {"Y"}
