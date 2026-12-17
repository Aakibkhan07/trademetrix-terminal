"""BuyerStrategyRunner — standalone runner for options-buying strategies.

Subscribes to underlying index ticks, aggregates 5-min candles, and feeds
them to strategy instances. Each active strategy runs in its own asyncio.Task.
State is stored in-memory with Redis as secondary (for restart recovery).
"""

import asyncio
import logging
from datetime import datetime, timezone, timedelta

from core.cache import cache
from core.config import settings
from core.models import Tick
from market.candle_aggregator import CandleAggregator
from market.data_socket import shared_socket
from strategies import get_strategy

logger = logging.getLogger(__name__)

IST = timezone(timedelta(hours=5, minutes=30))

BUYER_KEYS = frozenset({"momentum_breakout_buyer", "trend_rider_buyer", "long_straddle", "hero_zero", "signal_option_buyer"})
CACHE_ACTIVE_KEY = "buyer_runner:active"
CACHE_CONFIG_PREFIX = "buyer_runner:config:"
CACHE_INDEX_PREFIX = "buyer_runner:index:"
POLL_INTERVAL = 30
CANDLE_INTERVAL = "5m"

DEFAULT_USER_ID = settings.default_buyer_user_id


def _feed_keys(index_symbol: str) -> tuple[str, ...]:
    """Symbols a buyer strategy listens on for ``index_symbol`` ticks.

    The broker feed publishes index ticks under the broker's spot symbol
    (``NSE:NIFTY50-INDEX``, ``BSE:SENSEX-INDEX``), and the shared socket routes a
    tick only to listeners of that exact symbol. Listening on the bare name alone
    ("NIFTY") meant no live tick ever reached a buyer strategy. The bare name is kept
    for feeds that publish it.
    """
    from market.fyers_symbols import INDEX_SPOT

    bare = (index_symbol or "").strip()
    spot = INDEX_SPOT.get(bare.upper())
    return (spot, bare) if spot and spot != bare else (bare,)


WARMUP_DAYS = 6
WARMUP_INTERVAL = "15m"


def completed_candles(rows: list, now: datetime, interval_sec: int = 900) -> list:
    """Candles from ``rows`` whose period has fully closed before ``now``, oldest first."""
    from core.models import Candle

    out = []
    cutoff = now.timestamp() - interval_sec
    for r in rows or []:
        try:
            c = r if isinstance(r, Candle) else Candle(**r)
        except Exception:  # noqa: BLE001 - a malformed row is skipped
            continue
        ts = c.timestamp
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        if ts.timestamp() <= cutoff:
            out.append(c)
    out.sort(key=lambda c: c.timestamp)
    return out


async def _warm_up(instance, strategy_id: str, index_symbol: str, config: dict) -> None:
    """Give a strategy the recent index history it would have had in a backtest."""
    warm = getattr(instance, "warm_up", None)
    if warm is None:
        return
    try:
        from market.historical import historical_engine

        exchange = "BSE" if index_symbol.upper() in ("SENSEX", "BANKEX") else "NSE"
        user_id = config.get("user_id") or DEFAULT_USER_ID or None
        rows = await historical_engine.get_historical(
            index_symbol, exchange, interval=WARMUP_INTERVAL, days=WARMUP_DAYS, user_id=user_id,
        )
        candles = completed_candles(rows, datetime.now(timezone.utc))
        taken = await warm(candles)
        if taken:
            logger.info("Warmed up %s with %d past %s candles", strategy_id, taken, WARMUP_INTERVAL)
    except Exception as e:  # noqa: BLE001 - a strategy without history still runs
        logger.warning("Warm-up failed for %s: %s", strategy_id, e)


def _instrument_master_ready() -> bool:
    """True once the instrument master that lot sizes come from is installed.

    A buyer strategy resolves its lot size once, in on_start, and stops for the day
    when it cannot. The master is downloaded in the background after boot (about 20
    seconds on the demo), so a strategy started earlier always found no lot size.
    """
    try:
        from market.dhan_instruments import dhan_instrument_provider
        return dhan_instrument_provider.is_loaded()
    except Exception:  # noqa: BLE001 - a readiness probe must not raise
        return False

def _cfg(strategy_id: str, key: str, index: str, **params) -> dict:
    """One auto-started option-buying strategy, trading in paper on live data.

    ``backtest_mode`` is False so entries and exits become real paper orders that
    users see in Orders and Positions. They were True, so these strategies only
    kept trades in memory and nothing ever reached a user's account.
    """
    base = {
        "strategy_id": strategy_id,
        "strategy_key": key,
        "user_id": DEFAULT_USER_ID,
        "index": index,
        "backtest_mode": False,
        # ₹1,00,000 per strategy, risking 1% (₹1,000) a trade. With ₹50,000 the
        # ₹500 budget was below one lot's risk for Hero Zero and for many SENSEX
        # entries, so those strategies sized to zero lots and never traded.
        "capital": 100000.0,
        "risk_per_trade_pct": 1.0,
        "max_outlay_pct": 10.0,
        "itm_offset_steps": 0,
        # Target 1:2 by default, inside the platform's 1:2 to 1:5 band; the trailing
        # stop (breakeven at +1R, then a peak giveback) protects winners on the way.
        "rr_target": 2.0,
        "rr_min": 2.0,
        "rr_max": 5.0,
        "trail_giveback_pct": 25.0,
    }
    base.update(params)
    return base


AUTO_CONFIGS: dict[str, dict] = {
    "B1-momentum": _cfg("B1-momentum", "momentum_breakout_buyer", "NIFTY",
                        sl_pct=10.0, vol_mult=1.5, time_stop_min=30),
    "B1-momentum-sensex": _cfg("B1-momentum-sensex", "momentum_breakout_buyer", "SENSEX",
                               sl_pct=10.0, vol_mult=1.5, time_stop_min=30),
    "B2-trend-rider": _cfg("B2-trend-rider", "trend_rider_buyer", "NIFTY",
                           sl_pct=10.0, time_stop_min=40),
    "B2-trend-rider-sensex": _cfg("B2-trend-rider-sensex", "trend_rider_buyer", "SENSEX",
                                  sl_pct=10.0, time_stop_min=40),
    "B3-straddle": _cfg("B3-straddle", "long_straddle", "NIFTY",
                        time_stop_min=45, combined_loss_pct=10, leg_target_multiple=1.2),
    "B3-straddle-sensex": _cfg("B3-straddle-sensex", "long_straddle", "SENSEX",
                               time_stop_min=45, combined_loss_pct=10, leg_target_multiple=1.2),
    "HZ-nifty": _cfg("HZ-nifty", "hero_zero", "NIFTY", sl_pct=40.0, rr_target=3.5),
    "HZ-sensex": _cfg("HZ-sensex", "hero_zero", "SENSEX", sl_pct=40.0, rr_target=3.5),
}

#: Strategies that copy to assigned users, best first, in the order a plan unlocks
#: them (Monthly 2, Quarterly 4, Half-Yearly and up all). Ranked by the 60-day 5m
#: backtest of Dec 16 2026 (estimated premiums, no costs): trend SENSEX 63% won
#: +44%, momentum SENSEX +21%, trend NIFTY +18%, straddle SENSEX +10%, straddle
#: NIFTY +4%. Hero Zero is unranked until its backtest runs on the fixed clock.
#: Momentum NIFTY lost 7.7% and is last: it keeps running for the admin's record
#: but is not assigned to customers.
PLAN_STRATEGY_ORDER: tuple[str, ...] = (
    "B2-trend-rider-sensex",
    "B1-momentum-sensex",
    "B2-trend-rider",
    "B3-straddle-sensex",
    "B3-straddle",
    "HZ-nifty",
    "HZ-sensex",
    "B1-momentum",
)


def promoted_config(row: dict) -> dict:
    """Runner config for a strategy promoted from research: paper, for the default user."""
    params = dict(row.get("params") or {})
    return {
        **params,
        "strategy_id": row["strategy_id"],
        "strategy_key": row["strategy_key"],
        "index": row.get("index") or "NIFTY",
        "user_id": DEFAULT_USER_ID,
        "backtest_mode": False,
    }


async def load_promoted_configs() -> dict[str, dict]:
    """Active strategies promoted from research (table promoted_strategies)."""
    try:
        from core.db import async_supabase, get_supabase

        res = await async_supabase(
            lambda: get_supabase().table("promoted_strategies")
            .select("strategy_id,strategy_key,index,params").eq("active", True).execute()
        )
        rows = getattr(res, "data", None) or []
    except Exception as e:  # noqa: BLE001 - the built-in set still runs without it
        logger.warning("Could not load promoted strategies: %s", e)
        return {}
    return {r["strategy_id"]: promoted_config(r) for r in rows if r.get("strategy_id") and r.get("strategy_key") in BUYER_KEYS}


async def built_in_configs() -> dict[str, dict]:
    """Everything the runner starts on its own: AUTO_CONFIGS plus promoted research strategies."""
    return {**AUTO_CONFIGS, **(await load_promoted_configs())}


class BuyerStrategyRunner:
    def __init__(self):
        self._running = False
        self._loop_task: asyncio.Task | None = None
        self._tasks: dict[str, asyncio.Task] = {}
        self._bg_tasks: set[asyncio.Task] = set()
        self._active: list[str] = []
        self._configs: dict[str, dict] = {}
        self._indices: dict[str, str] = {}
        self._auto_activated_today: bool = False
        self._auto_today_str: str = ""
        self._waiting_logged: bool = False

    async def start(self):
        if self._running:
            return
        self._running = True
        await self._rehydrate()
        self._loop_task = asyncio.create_task(self._run_loop())
        logger.info("BuyerStrategyRunner started with %d active strategies", len(self._active))

    async def stop(self):
        self._running = False
        if self._loop_task:
            self._loop_task.cancel()
            self._loop_task = None
        for sid in list(self._tasks.keys()):
            await self._cancel_task(sid)
        self._active.clear()
        self._configs.clear()
        self._indices.clear()
        logger.info("BuyerStrategyRunner stopped")

    async def _rehydrate(self):
        active = await cache.get(CACHE_ACTIVE_KEY, [])
        if isinstance(active, list):
            for sid in active:
                cfg = await cache.get(f"{CACHE_CONFIG_PREFIX}{sid}")
                idx = await cache.get(f"{CACHE_INDEX_PREFIX}{sid}", "NIFTY")
                if cfg:
                    self._active.append(sid)
                    self._configs[sid] = cfg
                    self._indices[sid] = idx
        if self._active:
            # The built-in strategies take their settings from this release, not from
            # a cached copy: a cached config outlives a deploy by a day and kept
            # yesterday's settings (backtest-only trading) running after the fix.
            for sid, cfg in (await built_in_configs()).items():
                if sid not in self._active:
                    self._active.append(sid)
                self._configs[sid] = cfg
                self._indices[sid] = cfg.get("index", "NIFTY")
                self._persist_config(sid)
            self._persist_active()
            logger.info("Rehydrated %d buyer strategies from cache", len(self._active))

    def _bg(self, coro):
        task = asyncio.create_task(coro)
        self._bg_tasks.add(task)
        task.add_done_callback(self._bg_tasks.discard)

    def _persist_active(self):
        self._bg(cache.set(CACHE_ACTIVE_KEY, self._active, ttl=86400))

    def _persist_config(self, sid: str):
        cfg = self._configs.get(sid)
        idx = self._indices.get(sid, "NIFTY")
        if cfg:
            self._bg(cache.set(f"{CACHE_CONFIG_PREFIX}{sid}", cfg, ttl=86400))
            self._bg(cache.set(f"{CACHE_INDEX_PREFIX}{sid}", idx, ttl=86400))

    def _remove_config(self, sid: str):
        self._bg(cache.delete(f"{CACHE_CONFIG_PREFIX}{sid}"))
        self._bg(cache.delete(f"{CACHE_INDEX_PREFIX}{sid}"))

    async def _auto_activate(self):
        logger.info("Market open — auto-activating all buyer strategies")
        configs = await built_in_configs()
        for sid, cfg in configs.items():
            index = cfg.get("index", "NIFTY")
            await self.activate(sid, cfg, index)
        self._auto_activated_today = True
        logger.info("Auto-activated %d buyer strategies", len(configs))

    async def _run_loop(self):
        while self._running:
            try:
                await self._sync()
            except Exception:
                logger.exception("BuyerStrategyRunner sync error")
            await asyncio.sleep(POLL_INTERVAL)

    async def _sync(self):
        now = datetime.now(IST)
        market_open = now.hour * 60 + now.minute >= 9 * 60 + 15
        market_close = now.hour * 60 + now.minute > 15 * 60 + 30
        today = now.strftime("%Y%m%d")

        # Reset auto-activate flag on new day or after market close
        if today != self._auto_today_str:
            self._auto_activated_today = False
            self._auto_today_str = today
        if market_close:
            self._auto_activated_today = True

        # Auto-activate the built-in strategies when market opens (once per day)
        if market_open and not self._auto_activated_today and not self._active:
            await self._auto_activate()

        # Hold every start until contract metadata is installed; on_start resolves
        # the lot size once and gives up for the day when it is missing.
        master_ready = _instrument_master_ready()
        if not master_ready and market_open and not market_close and self._active:
            if not self._waiting_logged:
                logger.info("Buyer strategies waiting for the instrument master before starting")
                self._waiting_logged = True
        for sid in list(self._active):
            if sid in self._tasks and not self._tasks[sid].done():
                continue
            if market_close:
                continue
            if not market_open:
                continue
            if not master_ready:
                continue
            cfg = self._configs.get(sid)
            if not cfg:
                continue
            idx = self._indices.get(sid, "NIFTY")
            task = asyncio.create_task(self._feed_loop(sid, cfg, idx))
            self._tasks[sid] = task
            logger.info("Started buyer strategy: %s (%s)", sid, cfg.get("strategy_key", "?"))

        for sid in list(self._tasks.keys()):
            if sid not in self._active:
                await self._cancel_task(sid)

    async def activate(self, strategy_id: str, config: dict, index: str = "NIFTY") -> bool:
        if strategy_id not in self._active:
            self._active.append(strategy_id)
        self._configs[strategy_id] = config
        self._indices[strategy_id] = index
        self._persist_active()
        self._persist_config(strategy_id)
        logger.info("Buyer strategy activated: %s key=%s index=%s", strategy_id, config.get("strategy_key"), index)
        return True

    async def deactivate(self, strategy_id: str) -> bool:
        if strategy_id in self._active:
            self._active.remove(strategy_id)
        self._configs.pop(strategy_id, None)
        self._indices.pop(strategy_id, None)
        await self._cancel_task(strategy_id)
        self._persist_active()
        self._remove_config(strategy_id)
        logger.info("Buyer strategy deactivated: %s", strategy_id)
        return True

    async def get_statuses(self) -> list[dict]:
        result = []
        for sid in self._active:
            cfg = self._configs.get(sid, {})
            idx = self._indices.get(sid, "")
            running = sid in self._tasks and not self._tasks[sid].done()
            result.append({
                "strategy_id": sid,
                "strategy_key": cfg.get("strategy_key", ""),
                "index": idx,
                "running": running,
                "config": cfg,
            })
        return result

    async def _cancel_task(self, sid: str):
        task = self._tasks.pop(sid, None)
        if task and not task.done():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass

    async def _feed_loop(self, strategy_id: str, config: dict, index_symbol: str):
        tick_queue: asyncio.Queue[Tick] = asyncio.Queue(maxsize=500)
        stop_event = asyncio.Event()

        strategy_key = config.get("strategy_key", "")
        try:
            cls = get_strategy(strategy_key)
        except ValueError:
            logger.error("Unknown strategy key: %s", strategy_key)
            return

        instance = cls(config)
        try:
            await instance.on_start()
        except Exception as e:
            logger.error("on_start failed for %s: %s", strategy_id, e)
            return
        await _warm_up(instance, strategy_id, index_symbol, config)

        aggregator = CandleAggregator(index_symbol, CANDLE_INTERVAL)
        subscribe_keys = _feed_keys(index_symbol)
        live_feed_active = False

        dropped_ticks = 0

        async def tick_handler(tick: Tick) -> None:
            nonlocal dropped_ticks
            if tick.symbol in subscribe_keys or tick.symbol.endswith(f":{index_symbol}"):
                try:
                    await asyncio.wait_for(tick_queue.put(tick), timeout=1)
                except asyncio.QueueFull:
                    dropped_ticks += 1
                    if dropped_ticks == 1 or dropped_ticks % 100 == 0:
                        logger.warning("Tick queue full for %s — dropped %d ticks", strategy_id, dropped_ticks)
                except asyncio.TimeoutError:
                    dropped_ticks += 1

        for key in subscribe_keys:
            shared_socket.subscribe(key, tick_handler)
        logger.info("Buyer runner subscribed to %s for %s", "/".join(subscribe_keys), strategy_id)

        try:
            while not stop_event.is_set():
                try:
                    tick = await asyncio.wait_for(tick_queue.get(), timeout=30)
                    live_feed_active = True
                    candle = aggregator.add_tick(tick)
                    if candle:
                        try:
                            await instance.on_candle(candle)
                        except Exception as e:
                            logger.error("on_candle error %s: %s", strategy_id, e)
                except asyncio.TimeoutError:
                    if live_feed_active:
                        continue
                    logger.debug("Waiting for first tick for %s", strategy_id)

        except asyncio.CancelledError:
            pass
        except Exception as e:
            logger.exception("Buyer feed loop error for %s: %s", strategy_id, e)
        finally:
            for key in subscribe_keys:
                shared_socket.unsubscribe(key, tick_handler)
            try:
                await instance.on_stop()
            except Exception as e:
                logger.warning("on_stop error %s: %s", strategy_id, e)
            logger.info("Buyer feed loop ended for %s", strategy_id)


buyer_strategy_runner = BuyerStrategyRunner()
