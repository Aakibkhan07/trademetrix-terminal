import logging
from datetime import datetime
from typing import cast

from engine.backtest import fetch_historical_data
from engine.buyer_strategy_runner import AUTO_CONFIGS, BUYER_KEYS, buyer_strategy_runner
from strategies import get_strategy
from strategies.buyer_backtest import BuyerBacktestEngine

logger = logging.getLogger(__name__)

_NOT_SETTINGS = frozenset({"strategy_id", "user_id", "index", "backtest_mode", "capital"})


def live_settings_for(strategy_key: str, index: str) -> dict:
    """Settings of the built-in strategy that trades ``strategy_key`` on ``index``.

    Empty when no built-in strategy matches; the strategy's defaults then apply.
    """
    idx = (index or "").upper()
    for cfg in AUTO_CONFIGS.values():
        if cfg.get("strategy_key") == strategy_key and str(cfg.get("index", "")).upper() == idx:
            return {k: v for k, v in cfg.items() if k not in _NOT_SETTINGS}
    return {}


async def _india_vix_closes(days: int, user_id: str) -> dict:
    """Daily India VIX closes by IST date, used as the backtest's option volatility.

    Empty when unavailable; the pricer then uses a fixed default and says so.
    """
    from datetime import date as _date

    try:
        rows = await fetch_historical_data(
            symbol="NSE:INDIAVIX-INDEX", exchange="NSE", interval="1d", days=days + 10, user_id=user_id,
        )
    except Exception as e:  # noqa: BLE001
        logger.info("India VIX history unavailable for backtest pricing: %s", e)
        return {}
    out: dict = {}
    for r in rows or []:
        ts = r.get("timestamp") if isinstance(r, dict) else getattr(r, "timestamp", None)
        close = r.get("close") if isinstance(r, dict) else getattr(r, "close", None)
        if not ts or not close:
            continue
        try:
            d = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
            if d.tzinfo is not None:
                from strategies.backtest_pricing import IST
                d = d.astimezone(IST)
            out[_date(d.year, d.month, d.day)] = float(close)
        except ValueError:
            continue
    return out


class BuyerStrategyService:
    async def activate(
        self,
        user_id: str,
        strategy_id: str,
        strategy_key: str,
        index: str,
        config: dict,
    ) -> dict:
        from core.capabilities import resolve_capabilities_by_id

        if strategy_key not in BUYER_KEYS:
            raise ValueError(f"Unknown buyer strategy: {strategy_key}")
        try:
            get_strategy(strategy_key)
        except ValueError:
            raise ValueError(f"Strategy class not found: {strategy_key}")

        if index not in ("NIFTY", "SENSEX"):
            raise ValueError("index must be NIFTY or SENSEX")

        caps = await resolve_capabilities_by_id(user_id)
        statuses = await buyer_strategy_runner.get_statuses()
        user_active = sum(
            1 for s in (statuses if isinstance(statuses, list) else statuses.values())
            if s.get("user_id") == user_id and s.get("status") == "RUNNING"
        )
        if user_active >= caps.max_active_strategies:
            raise ValueError(
                f"Your plan allows a maximum of {caps.max_active_strategies} active strategies."
            )

        merged_config = {
            "strategy_id": strategy_id,
            "user_id": user_id,
            "index": index,
            "strategy_key": strategy_key,
            **config,
        }
        success = await buyer_strategy_runner.activate(strategy_id, merged_config, index)
        if not success:
            raise RuntimeError("Failed to activate strategy")
        return {"message": "Strategy activated", "strategy_id": strategy_id}

    async def deactivate(self, strategy_id: str) -> dict:
        success = await buyer_strategy_runner.deactivate(strategy_id)
        if not success:
            raise ValueError("Strategy not found or already inactive")
        return {"message": "Strategy deactivated"}

    async def status(self) -> dict:
        statuses = await buyer_strategy_runner.get_statuses()
        return {"strategies": statuses}

    async def backtest(
        self,
        user_id: str,
        strategy_key: str,
        symbol: str,
        exchange: str,
        interval: str,
        days: int,
        initial_capital: float,
        config: dict,
    ) -> dict:
        if strategy_key not in BUYER_KEYS:
            raise ValueError(f"Unknown buyer strategy: {strategy_key}")
        try:
            get_strategy(strategy_key)
        except ValueError:
            raise ValueError(f"Strategy class not found: {strategy_key}")

        merged_config = {
            # The settings the strategy runs with in paper, so a backtest measures
            # the same stop, target and trail that users get. The caller's own
            # values still win.
            **live_settings_for(strategy_key, symbol),
            "strategy_id": f"bt_{strategy_key}_{datetime.now().strftime('%Y%m%d_%H%M%S')}",
            "user_id": user_id,
            "index": symbol,
            "capital": initial_capital,
            **config,
        }

        try:
            candles = await fetch_historical_data(
                symbol=symbol,
                exchange=exchange,
                interval=interval,
                days=days,
                user_id=user_id,
            )
        except ValueError:
            # Real-data honesty contract (v1.7.0): never backtest on fabricated
            # candles — surface the data gap to the caller (route → 400).
            raise
        except Exception as e:
            raise ValueError(f"No real market data available for {symbol}: {e}") from e

        if not candles:
            raise ValueError(f"No real market data available for {symbol} ({interval}, {days}d)")

        vix_closes = await _india_vix_closes(days, user_id)
        engine = BuyerBacktestEngine(strategy_key, merged_config, initial_capital, vix_closes=vix_closes)
        results = await engine.run(cast(list, candles))

        return {
            "symbol": symbol,
            "strategy": strategy_key,
            "interval": interval,
            "days": days,
            **results,
        }

    @staticmethod
    def _parse_interval_minutes(interval: str) -> int:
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
            return 5
