import logging

from core.models import Candle
from market.cache import market_cache

logger = logging.getLogger(__name__)


#: Yahoo's own history depth per intraday interval, in days. Asking for more (e.g.
#: period "1y" at 15m) makes Yahoo return nothing at all rather than the most
#: recent part, which is how NIFTY 15m 365d backtests ended up with 0 candles.
_YAHOO_INTRADAY_MAX_DAYS = {
    "1m": 7, "2m": 59, "5m": 59, "15m": 59, "30m": 59, "90m": 59,
    "60m": 729, "1h": 729,
}


def _yahoo_period(days: int, interval: str = "1d") -> str:
    """Map a requested window (days) to a yfinance period token.

    yfinance only accepts fixed tokens (1mo/3mo/6mo/1y/2y/5y/10y/max) — a raw
    "{N}d" string (e.g. "1825d") is invalid and empties the response, which is
    exactly the old 60-day ceiling. Token beats raw days whenever it covers
    the window; 10y as the hard cap.
    """
    d = max(1, int(days))
    cap = _YAHOO_INTRADAY_MAX_DAYS.get((interval or "").lower())
    if cap is not None and d > cap:
        # Return the most recent `cap` days instead of an empty frame.
        return f"{cap}d"
    if d <= 30:
        return "1mo"
    if d <= 90:
        return "3mo"
    if d <= 180:
        return "6mo"
    if d <= 365:
        return "1y"
    if d <= 730:
        return "2y"
    if d <= 1825:
        return "5y"
    return "10y"


class HistoricalDataEngine:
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

    async def get_historical(
        self,
        symbol: str,
        exchange: str = "NSE",
        interval: str = "15m",
        days: int = 7,
        user_id: str | None = None,
    ) -> list[dict]:
        cache_key = f"historical:{symbol}:{exchange}:{interval}:{days}:{user_id or 'anon'}"
        ttl = self._interval_ttl(interval)
        cached = market_cache.get_quote(cache_key)
        if cached:
            return cached.get("candles", [])

        candles = await self._fetch_from_broker(symbol, exchange, interval, days, user_id)
        if not candles:
            logger.warning("No historical data available for %s from broker", symbol)
            return []

        market_cache.put_quote(cache_key, {"candles": candles})
        return candles

    async def get_supported_intervals(self, broker: str = "") -> list[str]:
        base = ["1m", "5m", "15m", "30m", "60m", "1d"]
        if broker == "fyers":
            return base + ["2m", "3m", "10m", "20m", "120m", "180m", "240m", "360m", "480m", "720m", "960m"]
        return base

    async def _fetch_from_broker(
        self, symbol: str, exchange: str, interval: str, days: int, user_id: str | None
    ) -> list[dict]:
        if not user_id:
            return await self._fetch_from_yahoo(symbol, exchange, interval, days)
        from core.db import async_supabase, get_supabase
        from core.security import decrypt_broker_credentials

        import time

        try:
            supabase = get_supabase()
            cred = await async_supabase(lambda: supabase.table("broker_credentials").select("*").eq("user_id", user_id).eq("broker", "fyers").single().execute())
            if not cred.data:
                return await self._fetch_from_yahoo(symbol, exchange, interval, days)

            row = cred.data
            client_id = decrypt_broker_credentials(row["encrypted_api_key"])
            raw_token = decrypt_broker_credentials(row["encrypted_access_token"])
            if not raw_token:
                return await self._fetch_from_yahoo(symbol, exchange, interval, days)

            fyers_symbol = self._map_symbol(symbol, exchange)
            fyers_interval = self._map_interval(interval)

            now = int(time.time())
            start_ts = str(now - days * 86400)

            from brokers.fyers_adapter import FyersAdapter

            adapter = FyersAdapter()
            await adapter.authenticate({"client_id": client_id, "access_token": raw_token})
            candles = await adapter.get_historical(fyers_symbol, fyers_interval, start_ts, str(now))
            if candles:
                logger.info("Fetched %d candles from Fyers for %s", len(candles), fyers_symbol)
                return [self._candle_to_dict(c) for c in candles]
        except Exception as e:
            logger.warning("Broker historical fetch failed: %s", e)
        return await self._fetch_from_yahoo(symbol, exchange, interval, days)

    async def _fetch_from_yahoo(
        self, symbol: str, exchange: str, interval: str, days: int
    ) -> list[dict]:
        # Gate on the MAPPED symbol: the app's canonical bare index symbols
        # ("NIFTY50-INDEX", "NIFTYIT-INDEX", …) carry no exchange prefix but map
        # to valid Yahoo tickers via _map_symbol + YAHOO_SYMBOL_MAP.
        mapped = self._map_symbol(symbol, exchange)
        if ":" not in mapped and mapped.upper() not in ("NIFTY", "BANKNIFTY", "FINNIFTY", "SENSEX"):
            return []
        try:
            from providers.yahoo import fetch_historical

            period = _yahoo_period(days, interval)
            candles = await fetch_historical(mapped, interval=interval, period=period)
            if candles:
                logger.info("Fetched %d candles from Yahoo fallback for %s", len(candles), symbol)
                return [self._candle_to_dict(c) for c in candles]
        except Exception as e:
            logger.warning("Yahoo fallback fetch failed for %s: %s", symbol, e)
        return []

    def _interval_ttl(self, interval: str) -> int:
        mins = self._parse_interval_minutes(interval)
        if mins <= 1:
            return 60
        if mins <= 5:
            return 300
        if mins <= 60:
            return 600
        return 3600

    def _parse_interval_minutes(self, interval: str) -> int:
        interval = interval.lower().strip()
        try:
            if interval.endswith("min"):
                return int(interval.replace("min", ""))
            if interval.endswith("h"):
                return int(interval.replace("h", "")) * 60
            if interval.endswith("d"):
                return int(interval.replace("d", "")) * 1440
            if interval.endswith("m"):
                return int(interval.replace("m", ""))
            return int(interval)
        except (ValueError, AttributeError):
            return 15

    def _map_symbol(self, symbol: str, exchange: str) -> str:
        mapping = {
            "NIFTY": "NSE:NIFTY50-INDEX",
            "BANKNIFTY": "NSE:NIFTYBANK-INDEX",
            "FINNIFTY": "NSE:FINNIFTY-INDEX",
            "SENSEX": "BSE:SENSEX-INDEX",
        }
        if symbol.upper() in mapping:
            return mapping[symbol.upper()]
        if ":" in symbol:
            return symbol
        return f"{exchange}:{symbol}"

    def _map_interval(self, interval: str) -> str:
        mins = self._parse_interval_minutes(interval)
        fyers_map = {
            1: "1", 2: "2", 3: "3", 5: "5", 10: "10", 15: "15", 20: "20",
            30: "30", 60: "60", 120: "120", 180: "180", 240: "240",
            360: "360", 480: "480", 720: "720", 960: "960", 1440: "D",
        }
        return fyers_map.get(mins, "15")

    def _candle_to_dict(self, c: Candle) -> dict:
        return {
            "symbol": c.symbol,
            "exchange": c.exchange.value if hasattr(c.exchange, "value") else str(c.exchange),
            "interval": c.interval,
            "open": c.open,
            "high": c.high,
            "low": c.low,
            "close": c.close,
            "volume": c.volume,
            "timestamp": c.timestamp.isoformat() if hasattr(c.timestamp, "isoformat") else str(c.timestamp),
            "oi": c.oi,
        }


historical_engine = HistoricalDataEngine()
