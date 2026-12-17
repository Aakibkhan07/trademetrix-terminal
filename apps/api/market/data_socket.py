import asyncio
import inspect
import json
import logging
import time
from datetime import datetime, timezone
from collections.abc import Callable

from core.config import settings
from core.models import Tick
from market.observability import market_metrics

logger = logging.getLogger(__name__)


def token_fingerprint(token: str) -> str:
    """Short, non-reversible id of a token, for telling two tokens apart."""
    import hashlib

    return hashlib.sha256((token or "").encode()).hexdigest()[:16]


class SharedDataSocket:
    _instance = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._initialized = False
        return cls._instance

    def __init__(self):
        if self._initialized:
            return
        self._initialized = True
        self._subscribers: dict[str, set[Callable]] = {}
        self._broker_feeds: dict[str, asyncio.Task] = {}
        self._broker_adapters: dict[str, object] = {}
        self._running = False
        self._active_connections = 0
        self._heartbeat_task: asyncio.Task | None = None
        self._last_tick_time: dict[str, int] = {}
        self._total_ticks = 0
        self._gap_ticks = 0
        self._feed_extra: dict = {}
        #: A hash of the token each broker feed started with, so the keeper can tell
        #: when a re-auth saved a new one. The stored ciphertext changes on every
        #: re-encrypt, so it cannot be compared; the decrypted token can.
        self._feed_token_hash: dict[str, str] = {}

    @property
    def active_connections(self) -> int:
        return self._active_connections

    def increment_connections(self) -> None:
        self._active_connections += 1
        market_metrics.set_active_connections(self._active_connections)

    def decrement_connections(self) -> None:
        self._active_connections = max(0, self._active_connections - 1)
        market_metrics.set_active_connections(self._active_connections)

    async def start(self):
        self._running = True
        self._heartbeat_task = asyncio.create_task(self._heartbeat_loop())
        self._redis_sub_task = asyncio.create_task(self._redis_subscriber())
        logger.info("SharedDataSocket started with Redis pub/sub subscriber")

    async def _redis_subscriber(self):
        retry_delay = 1.0
        while self._running:
            try:
                from core.cache import cache
                import redis.asyncio as aioredis
                r = aioredis.from_url(
                    settings.redis_url,
                    decode_responses=True,
                    socket_connect_timeout=2,
                    socket_timeout=2,
                )
                await r.ping()
                pubsub = r.pubsub()
                await pubsub.psubscribe("market:ticks:*")
                logger.info("Redis pub/sub subscriber listening on market:ticks:*")
                retry_delay = 1.0

                async for msg in pubsub.listen():
                    if self._running and msg["type"] == "pmessage":
                        try:
                            tick_data = json.loads(msg["data"])
                            symbol = tick_data.get("symbol", "")
                            tick = Tick(
                                symbol=symbol,
                                ltp=tick_data.get("ltp", 0.0),
                                volume=tick_data.get("vol_traded_today", 0),
                                bid=tick_data.get("bid", 0.0) or tick_data.get("ltp", 0.0),
                                ask=tick_data.get("ask", 0.0) or tick_data.get("ltp", 0.0),
                                open=tick_data.get("open_price", 0.0),
                                high=tick_data.get("high_price", 0.0),
                                low=tick_data.get("low_price", 0.0),
                                close=tick_data.get("prev_close_price", 0.0),
                                change=tick_data.get("ch", 0.0),
                                broker="fyers",
                                timestamp=datetime.now(timezone.utc),
                            )
                            await self.broadcast_tick(tick)
                        except (json.JSONDecodeError, KeyError, TypeError) as e:
                            logger.debug("Redis pub/sub parse error: %s", e)
                await r.aclose()
            except ImportError:
                logger.info("redis.asyncio not available -- Redis pub/sub disabled")
                return
            except asyncio.CancelledError:
                raise
            except Exception as e:
                logger.warning("Redis pub/sub disconnected, reconnecting in %.1fs: %s", retry_delay, e)
                await asyncio.sleep(retry_delay)
                retry_delay = min(retry_delay * 2, 30.0)

    async def stop(self):
        self._running = False
        if self._heartbeat_task:
            self._heartbeat_task.cancel()
            self._heartbeat_task = None
        if hasattr(self, "_redis_sub_task") and self._redis_sub_task:
            self._redis_sub_task.cancel()
            self._redis_sub_task = None
        for task in self._broker_feeds.values():
            task.cancel()
        self._broker_feeds.clear()
        logger.info("SharedDataSocket stopped")

    async def _heartbeat_loop(self):
        while self._running:
            await asyncio.sleep(30)
            logger.debug("DataSocket heartbeat: %d active connections, %d subscribed symbols",
                         self._active_connections, len(self._subscribers))

    def subscribe(self, symbol: str, callback: Callable[[Tick], None]) -> None:
        if symbol not in self._subscribers:
            self._subscribers[symbol] = set()
        self._subscribers[symbol].add(callback)

    def unsubscribe(self, symbol: str, callback: Callable) -> None:
        if symbol in self._subscribers:
            self._subscribers[symbol].discard(callback)
            if not self._subscribers[symbol]:
                del self._subscribers[symbol]

    async def broadcast_tick(self, tick: Tick) -> None:
        from market.cache import market_cache
        from market.observability import market_metrics

        market_cache.put_tick(tick)
        market_metrics.increment_ticks_processed(tick.broker or "unknown")

        now_ms = int(time.time() * 1000)
        last = self._last_tick_time.get(tick.symbol, 0)
        if last and (now_ms - last) > 5000:
            self._gap_ticks += 1
            logger.debug("Tick gap detected for %s: %dms since last tick", tick.symbol, now_ms - last)
        self._last_tick_time[tick.symbol] = now_ms
        self._total_ticks += 1

        callbacks = self._subscribers.get(tick.symbol, set()) | self._subscribers.get("*", set())
        tasks = []
        for cb in callbacks:
            try:
                if inspect.iscoroutinefunction(cb):
                    tasks.append(cb(tick))
                else:
                    cb(tick)
            except Exception as e:
                logger.error("Tick callback error: %s", e, exc_info=True)
        if tasks:
            results = await asyncio.gather(*tasks, return_exceptions=True)
            for i, r in enumerate(results):
                if isinstance(r, Exception):
                    logger.error("Tick callback %d raised: %s", i, r, exc_info=r)

    async def start_broker_feed(self, user_id: str, broker_type: str, symbols: list[str]) -> None:
        if broker_type in self._broker_feeds:
            logger.warning("Broker feed already running for %s", broker_type)
            raise RuntimeError(f"Broker feed already running for {broker_type}")

        from brokers import create_broker
        from core.db import async_supabase, get_supabase
        from core.security import decrypt_broker_credentials

        adapter = create_broker(broker_type)
        inner = getattr(adapter, "_inner", adapter)
        self._broker_adapters[broker_type] = inner
        raw_token = ""
        client_id = ""

        try:
            supabase = get_supabase()
            cred = await async_supabase(lambda: supabase.table("broker_credentials").select("*").eq("user_id", user_id).eq("broker", broker_type).single().execute())
            if cred.data:
                row = cred.data
                raw_token = decrypt_broker_credentials(row["encrypted_access_token"]) if row.get("encrypted_access_token") else ""
                client_id = decrypt_broker_credentials(row["encrypted_api_key"]) if row.get("encrypted_api_key") else ""
                secret_key = decrypt_broker_credentials(row["encrypted_secret_key"]) if row.get("encrypted_secret_key") else ""
                # Dhan stores its user-generated access token in `encrypted_secret_key` --
                # `DhanAdapter.authenticate` reads `access_token or secret_key` precisely
                # because of this. Reading only `encrypted_access_token` therefore handed
                # the Dhan feed an EMPTY token: authenticate raised "access_token
                # required", the `except` below swallowed it, and every Dhan market-data
                # feed silently fell back to Yahoo while the UI showed a connected broker.
                # The credential was present the whole time.
                if broker_type == "dhan" and not raw_token and secret_key:
                    raw_token = secret_key
                self._feed_extra = dict(row.get("additional_params") or {})
        except Exception as e:
            logger.warning("Could not load broker credentials (%s), will use Yahoo Finance fallback", e)

        try:
            await adapter.authenticate({
                "client_id": client_id or "",
                "secret_key": secret_key or "",
                "access_token": raw_token,
                **getattr(self, "_feed_extra", {}),
            })
        except Exception as e:
            logger.warning("Broker auth failed (%s), Yahoo Finance fallback will be used", e)

        async def feed_runner():
            try:
                await adapter.stream(symbols, self.broadcast_tick)
            except asyncio.CancelledError:
                logger.info("Broker feed %s cancelled", broker_type)
            except Exception as e:
                logger.error("Broker feed %s failed: %s", broker_type, e)
            finally:
                await adapter.disconnect()

        task = asyncio.create_task(feed_runner())
        task.add_done_callback(lambda _: self._broker_feeds.pop(broker_type, None))
        self._broker_feeds[broker_type] = task
        self._feed_token_hash[broker_type] = token_fingerprint(raw_token)
        logger.info("Broker feed started for %s with %d symbols (token=%s, yahoo_fallback=%s)", broker_type, len(symbols), bool(raw_token), not raw_token)

        await self._backfill_on_reconnect(user_id, broker_type, symbols)

    async def _backfill_on_reconnect(self, user_id: str, broker_type: str, symbols: list[str]) -> None:
        try:
            from brokers import create_broker
            from core.db import async_supabase, get_supabase
            from core.security import decrypt_broker_credentials

            supabase = get_supabase()
            cred = await async_supabase(lambda: supabase.table("broker_credentials").select("*").eq("user_id", user_id).eq("broker", broker_type).single().execute())
            if not cred.data:
                return
            row = cred.data
            raw_token = decrypt_broker_credentials(row["encrypted_access_token"]) if row.get("encrypted_access_token") else ""
            client_id = decrypt_broker_credentials(row["encrypted_api_key"]) if row.get("encrypted_api_key") else ""
            if not raw_token or not client_id:
                return

            adapter = create_broker(broker_type)
            try:
                await adapter.authenticate({"client_id": client_id, "access_token": raw_token})

                missed = [s for s in symbols if time.time() - self._last_tick_time.get(s, 0) > 5]
                if missed:
                    logger.info("Backfilling %d missed symbols for %s", len(missed), broker_type)
                    quotes = await adapter.get_quotes(missed)
                    for q in quotes:
                        tick = Tick(
                            symbol=q.symbol,
                            exchange=q.exchange,
                            last_price=q.last_price,
                            bid=q.bid,
                            ask=q.ask,
                            volume=q.volume,
                            oi=q.oi if hasattr(q, 'oi') else 0,
                            timestamp=datetime.now(timezone.utc),
                            broker=broker_type,
                        )
                        await self.broadcast_tick(tick)
            finally:
                await adapter.disconnect()
        except Exception as e:
            logger.debug("Backfill skipped for %s: %s", broker_type, e)

    def feed_status(self, symbols: list[str]) -> dict:
        """Running feeds, total ticks, and seconds since each symbol's last tick."""
        now_ms = int(time.time() * 1000)
        last: dict[str, float | None] = {}
        for sym in symbols:
            t = self._last_tick_time.get(sym)
            last[sym] = round((now_ms - t) / 1000, 1) if t else None
        return {
            "running_feeds": self.running_feeds(),
            "total_ticks": self._total_ticks,
            "seconds_since_last_tick": last,
        }

    def running_feeds(self) -> list[str]:
        """Brokers whose feed task is still alive."""
        return [b for b, t in self._broker_feeds.items() if not t.done()]

    def feed_has_ws(self, broker_type: str) -> bool:
        adapter = self._broker_adapters.get(broker_type)
        if adapter is None:
            return False
        ws = getattr(adapter, "_ws_instance", None)
        if ws is not None and bool(getattr(adapter, "_running", False)):
            return True
        token = getattr(adapter, "_access_token", "") or ""
        return bool(token)

    def feed_token_hash(self, broker_type: str) -> str | None:
        return self._feed_token_hash.get(broker_type)

    def get_broker_adapter(self, broker_type: str):
        return self._broker_adapters.get(broker_type)

    async def add_feed_symbols(self, broker_type: str, symbols: list[str]) -> list[str]:
        if broker_type not in self._broker_feeds:
            return list(symbols)
        adapter = self._broker_adapters.get(broker_type)
        if adapter is None:
            return list(symbols)
        subscribe = getattr(adapter, "subscribe_symbols", None)
        if not callable(subscribe):
            return list(symbols)
        try:
            pending = subscribe(symbols)
            logger.info("Feed %s extended (pending=%d)", broker_type, len(pending))
            return pending
        except Exception as e:
            logger.warning("Could not extend feed %s: %s", broker_type, e)
            return list(symbols)

    async def stop_broker_feed(self, broker_type: str) -> None:
        task = self._broker_feeds.pop(broker_type, None)
        self._broker_adapters.pop(broker_type, None)
        self._feed_token_hash.pop(broker_type, None)
        if task:
            task.cancel()
            logger.info("Broker feed stopped for %s", broker_type)

    async def stop_all_feeds(self) -> None:
        for broker_type in list(self._broker_feeds.keys()):
            await self.stop_broker_feed(broker_type)

    @property
    def subscribed_symbols(self) -> set[str]:
        return set(self._subscribers.keys()) - {"*"}

    def get_stats(self) -> dict:
        return {
            "active_connections": self._active_connections,
            "subscribed_symbols": len(self._subscribers),
            "running_feeds": list(self._broker_feeds.keys()),
            "heartbeat_running": self._heartbeat_task is not None and not self._heartbeat_task.done(),
            "total_ticks": self._total_ticks,
            "gap_ticks": self._gap_ticks,
        }


shared_socket = SharedDataSocket()
