"""Buyer strategies start only once the instrument master is installed, and
Hero Zero trades the index its runner config names."""

from datetime import datetime
from unittest.mock import patch

import pytest

from engine import buyer_strategy_runner as runner_mod
from engine.buyer_strategy_runner import AUTO_CONFIGS, IST, BuyerStrategyRunner
from strategies.hero_zero import HeroZero


class _FakeDatetime(datetime):
    @classmethod
    def now(cls, tz=None):
        return datetime(2026, 12, 16, 10, 0, tzinfo=IST)


async def _idle_feed_loop(self, sid, cfg, idx):  # noqa: ARG001 - stands in for the real loop
    return None


@pytest.fixture
def runner():
    r = BuyerStrategyRunner()
    r._active = ["HZ-sensex"]
    r._configs = {"HZ-sensex": dict(AUTO_CONFIGS["HZ-sensex"])}
    r._indices = {"HZ-sensex": "SENSEX"}
    r._auto_activated_today = True
    r._auto_today_str = "20261216"
    return r


@pytest.mark.asyncio
async def test_no_start_before_instrument_master_loads(runner):
    with patch.object(runner_mod, "datetime", _FakeDatetime), \
         patch.object(runner_mod, "_instrument_master_ready", return_value=False), \
         patch.object(BuyerStrategyRunner, "_feed_loop", _idle_feed_loop):
        await runner._sync()
    assert runner._tasks == {}
    assert runner._active == ["HZ-sensex"]


@pytest.mark.asyncio
async def test_starts_once_instrument_master_loads(runner):
    with patch.object(runner_mod, "datetime", _FakeDatetime), \
         patch.object(runner_mod, "_instrument_master_ready", return_value=False), \
         patch.object(BuyerStrategyRunner, "_feed_loop", _idle_feed_loop):
        await runner._sync()
    with patch.object(runner_mod, "datetime", _FakeDatetime), \
         patch.object(runner_mod, "_instrument_master_ready", return_value=True), \
         patch.object(BuyerStrategyRunner, "_feed_loop", _idle_feed_loop):
        await runner._sync()
    assert set(runner._tasks) == {"HZ-sensex"}


def test_master_ready_probe_reads_provider():
    from market.dhan_instruments import dhan_instrument_provider

    with patch.object(dhan_instrument_provider, "is_loaded", return_value=False):
        assert runner_mod._instrument_master_ready() is False
    with patch.object(dhan_instrument_provider, "is_loaded", return_value=True):
        assert runner_mod._instrument_master_ready() is True


def test_hero_zero_reads_index_from_runner_config():
    hz = HeroZero(dict(AUTO_CONFIGS["HZ-sensex"]))
    assert hz.bc.index == "SENSEX"
    assert hz.symbol == "SENSEX"


def test_hero_zero_symbol_still_wins_and_defaults_to_nifty():
    assert HeroZero({"symbol": "BANKNIFTY", "index": "SENSEX"}).bc.index == "BANKNIFTY"
    assert HeroZero({}).bc.index == "NIFTY"
    assert HeroZero(None).bc.index == "NIFTY"


def test_feed_keys_use_the_broker_spot_symbol():
    assert runner_mod._feed_keys("NIFTY") == ("NSE:NIFTY50-INDEX", "NIFTY")
    assert runner_mod._feed_keys("SENSEX") == ("BSE:SENSEX-INDEX", "SENSEX")
    assert runner_mod._feed_keys("NSE:NIFTY50-INDEX") == ("NSE:NIFTY50-INDEX",)


@pytest.mark.asyncio
async def test_feed_loop_receives_ticks_published_under_the_spot_symbol():
    import asyncio
    from datetime import UTC
    from datetime import datetime as real_dt

    from core.models import Exchange, Tick
    from market.data_socket import SharedDataSocket

    seen: list[str] = []

    class _Strategy:
        def __init__(self, cfg):
            pass

        async def on_start(self):
            return None

        async def on_candle(self, candle):
            return None

        async def on_stop(self):
            return None

    class _Agg:
        def __init__(self, symbol, interval):
            pass

        def add_tick(self, tick):
            seen.append(tick.symbol)
            return None

    socket = SharedDataSocket()
    with patch.object(runner_mod, "get_strategy", return_value=_Strategy), \
         patch.object(runner_mod, "CandleAggregator", _Agg), \
         patch.object(runner_mod, "shared_socket", socket):
        task = asyncio.create_task(
            BuyerStrategyRunner()._feed_loop("HZ-sensex", {"strategy_key": "hero_zero"}, "SENSEX")
        )
        await asyncio.sleep(0.05)
        tick = Tick(symbol="BSE:SENSEX-INDEX", exchange=Exchange.BSE, last_price=81000.0,
                    timestamp=real_dt.now(UTC), broker="fyers")
        await socket.broadcast_tick(tick)
        await asyncio.sleep(0.05)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
    assert seen == ["BSE:SENSEX-INDEX"]
