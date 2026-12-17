import asyncio
import logging
import time
from datetime import UTC, datetime
from typing import Any, cast

from application.interfaces.broker_oauth import EXECUTION

logger = logging.getLogger(__name__)
from core.db import async_supabase, get_supabase
from core.exceptions import BrokerTokenExpiredError
from core.models import NormalizedOrder
from core.resilience import CircuitBreakerError
from core.safe_query import async_safe_execute, async_safe_single
from engine.executor import ExecutionEngine
from engine.gate import execute_order
from engine.token_refresh import get_token_status

_engine_cache: dict[str, tuple[ExecutionEngine, float]] = {}
_engine_locks: dict[str, asyncio.Lock] = {}
_ENGINE_TTL = 120


class EngineService:
    def start_run(self, user_id: str, strategy_id: str, broker: str, mode: str, symbols: list[str]) -> dict:
        raise NotImplementedError("Use create_run instead")

    async def create_run(self, user_id: str, strategy_id: str, broker: str, mode: str, symbols: list[str] | None = None) -> dict:
        # The strategy has to exist before a run is recorded for it.
        #
        # This check used to be a foreign key: `strategy_runs.strategy_id` was uuid NOT NULL with
        # `REFERENCES strategies(id)`, so an unknown strategy was rejected by the database. Making the
        # column TEXT (to accept builder hex ids — see 20261003_06000) required dropping that key,
        # and with it went the only thing stopping a run being recorded for a strategy that does not
        # exist. Without this, `POST /engine/start` answers `{"status": "running"}` for any string at
        # all, and the runtime dashboard shows an active strategy with nothing behind it.
        #
        # Both vocabularies are checked: the legacy `strategies` catalogue (uuid ids) and the Strategy
        # Builder's `builder_strategies` (12 hex chars). `builder_strategies` has no `user_id`
        # column — it is keyed by id alone — so only the legacy table is user-scoped.
        if not await self._strategy_exists(user_id, strategy_id):
            logger.warning(
                "create_run refused: strategy %s does not exist for user %s — no run recorded",
                strategy_id, user_id,
            )
            return {
                "status": "error",
                "message": f"Strategy not found: {strategy_id}",
                "run_id": None,
            }

        payload = {
            "user_id": user_id,
            "strategy_id": strategy_id,
            "broker": broker,
            "mode": mode,
            "symbols": symbols or [],
            "status": "running",
            "started_at": datetime.now(UTC).isoformat(),
        }
        result = await async_supabase(lambda: get_supabase().table("strategy_runs").insert(payload).execute())
        # Do not index into the result blindly. An insert that succeeded but returned no row would
        # raise `IndexError: list index out of range`, and the caller sees an opaque
        # `INTERNAL_ERROR` with no indication that a run was never recorded. Answering with the
        # identifier it cannot produce is the honest outcome.
        rows = getattr(result, "data", None) or []
        if not rows:
            logger.error(
                "strategy_runs insert returned no row for user=%s strategy_id=%s — "
                "no run was recorded", user_id, strategy_id,
            )
            return {"status": "error", "message": "Run could not be recorded", "run_id": None}
        return {"run_id": cast(dict[str, Any], rows[0])["id"], "status": "running"}

    @staticmethod
    async def _strategy_exists(user_id: str, strategy_id: str) -> bool:
        """Whether `strategy_id` names a strategy this user can run — in either catalogue.

        A lookup that cannot complete is treated as "not found", so a database problem refuses the
        run rather than admitting a strategy id nobody verified. Refusing is the recoverable
        direction here: the caller sees an error and can retry, whereas a phantom `running` row is
        discovered later by someone wondering why a strategy is live that does not exist.
        """
        if not strategy_id:
            return False
        try:
            legacy = await async_safe_single(
                get_supabase().table("strategies").select("id")
                .eq("id", strategy_id).eq("user_id", user_id)
            )
            if legacy:
                return True
            built = await async_safe_single(
                get_supabase().table("builder_strategies").select("id").eq("id", strategy_id)
            )
            return bool(built)
        except Exception as e:
            logger.warning("Strategy existence check failed for %s: %s", strategy_id, e)
            return False

    async def stop_run(self, user_id: str, run_id: str) -> dict:
        await async_supabase(lambda: get_supabase().table("strategy_runs").update(
            {"status": "stopped", "stopped_at": datetime.now(UTC).isoformat()}
        ).eq("id", run_id).eq("user_id", user_id).execute())
        return {"message": "Engine stopped"}

    async def execute_trade(self, user_id: str, req: dict) -> dict:
        from core.models import Exchange, InstrumentType, OptionType, OrderSide, OrderType, ProductType

        is_paper = req.get("is_paper", False)
        if not is_paper:
            active_run = await async_safe_single(
                get_supabase().table("strategy_runs")
                .select("mode")
                .eq("user_id", user_id)
                .eq("status", "running")
                .limit(1)
            )
            if active_run and active_run.get("mode", "").upper() == "PAPER":
                is_paper = True

        from market.fyers_symbols import exchange_for, normalize_order_symbol, underlying_of

        # Turn what the trade screens send (e.g. symbol NIFTY16DEC24000CE with strike,
        # expiry "16DEC" and CE as separate fields) into the exchange symbol, so a paper
        # fill, its position and every later quote all use one real, priceable contract.
        instrument_type = str(req.get("instrument_type", "EQ") or "EQ").upper()
        symbol = normalize_order_symbol(
            req["symbol"],
            instrument_type=instrument_type,
            strike=req.get("strike_price"),
            expiry=req.get("expiry_date"),
            option_type=req.get("option_type"),
            exchange=str(req.get("exchange", "NSE") or "NSE"),
        )
        exchange = req.get("exchange", "NSE") or "NSE"
        if instrument_type in ("OPT", "FUT") and ":" in symbol:
            # NFO for NSE derivatives; BSE derivatives (SENSEX, BANKEX) are BSE.
            exchange = "BSE" if exchange_for(underlying_of(symbol)) == "BSE" else "NFO"

        order = NormalizedOrder(
            symbol=symbol,
            exchange=Exchange(exchange),
            side=OrderSide(req["side"]),
            order_type=OrderType(req.get("order_type", "MARKET")),
            product=ProductType(req.get("product", "INTRADAY")),
            quantity=req["quantity"],
            price=req.get("price", 0.0),
            trigger_price=req.get("trigger_price"),
            strategy_id=req.get("strategy_id"),
            instrument_type=InstrumentType(instrument_type),
            strike_price=req.get("strike_price"),
            expiry_date=req.get("expiry_date"),
            option_type=OptionType(req["option_type"]) if req.get("option_type") else None,
            source=req.get("source", "manual"),
            is_paper=is_paper,
        )
        result = await execute_order(user_id, order, source=req.get("source", "manual"))
        return {"result": result.model_dump()}

    async def get_orders(self, user_id: str, limit: int = 100) -> list[dict]:
        data = await async_safe_execute(
            get_supabase().table("orders").select("*")
            .eq("user_id", user_id).order("created_at", desc=True).limit(limit)
        )
        return data or []

    async def cancel_order(self, user_id: str, order_id: str) -> dict:
        from oms.manager import order_manager

        oms_order = order_manager.find_order(user_id, order_id)
        if oms_order:
            result = await order_manager.cancel_order(oms_order.oms_order_id)
            if result:
                return {"result": result.model_dump()}

        from execution import execution_manager
        from execution.models import ExecutionRequest

        creds = await async_safe_single(
            get_supabase().table("broker_credentials").select("broker").eq("user_id", user_id).eq("is_active", True)
        )
        if not creds:
            raise ValueError("No active broker configured")

        req = ExecutionRequest(
            user_id=user_id, broker=creds["broker"], symbol="", side="", quantity=0, source="cancel",
        )
        result = await execution_manager.cancel_order(req, order_id)
        return {"result": result.model_dump()}

    async def modify_order(self, user_id: str, order_id: str, changes: dict) -> dict:
        from execution import execution_manager
        from execution.models import ExecutionRequest

        creds = await async_safe_single(
            get_supabase().table("broker_credentials").select("broker").eq("user_id", user_id).eq("is_active", True)
        )
        if not creds:
            raise ValueError("No active broker configured")

        req = ExecutionRequest(
            user_id=user_id, broker=creds["broker"], symbol="", side="", quantity=0, source="modify",
        )
        result = await execution_manager.modify_order(req, order_id, changes)
        return {"result": result.model_dump()}

    async def add_order_note(self, user_id: str, order_id: str, note: str, tags: list[str] | None = None) -> dict:
        order = await async_safe_single(
            get_supabase().table("orders").select("id").eq("id", order_id).eq("user_id", user_id)
        )
        if not order:
            raise ValueError("Order not found")
        result = await async_supabase(lambda: get_supabase().table("journal_entries").insert({
            "user_id": user_id, "entry_type": "trade_note", "content": note,
            "tags": tags or [], "trade_ids": [order_id],
        }).execute())
        return {"note": result.data[0]}

    async def get_order_notes(self, user_id: str) -> dict:
        data = await async_safe_execute(
            get_supabase().table("journal_entries").select("*")
            .eq("user_id", user_id).eq("entry_type", "trade_note")
            .order("created_at", desc=True).limit(100)
        ) or []
        return {"notes": data}

    async def get_active_broker(self, user_id: str, *, role: str = EXECUTION) -> str | None:
        """The tenant's active broker for one role.

        `role='execution'` is what every order path means, and it is now stated rather
        than implied. The query was `is_active = True` with no ordering, which was only
        unambiguous because a tenant held one credential; now that an execution and a
        market-data credential can both be active, the unscoped form could return the
        market-data broker to an order path.
        """
        creds = await async_safe_single(
            get_supabase().table("broker_credentials")
            .select("broker")
            .eq("user_id", user_id)
            .eq("role", role)
            .eq("is_active", True)
            .limit(1)
        )
        return creds["broker"] if creds else None

    async def get_positions(self, user_id: str) -> list[dict]:
        from application.services.position_service import position_service

        return await position_service.get_user_positions_list(user_id)

    async def get_engine_for(self, user_id: str, broker: str) -> ExecutionEngine:
        """Public accessor for the cached per-user ExecutionEngine (canonical)."""
        return await self._get_engine(user_id, broker)

    async def get_funds(self, user_id: str) -> dict:
        paper_run = await async_safe_single(
            get_supabase().table("strategy_runs")
            .select("mode, broker")
            .eq("user_id", user_id)
            .eq("status", "running")
            .eq("mode", "PAPER")
            .limit(1)
        )
        if paper_run:
            from portfolio.manager import portfolio_manager
            # Paper funds come from the paper book, not the run's (price) broker.
            broker = "paper"
            try:
                await portfolio_manager.refresh_recent(user_id, broker)
                funds = await portfolio_manager.get_margin(user_id, broker)
                return funds.model_dump()
            except Exception:
                return {"total_margin": 0, "used_margin": 0, "available_margin": 0}

        broker = await self.get_active_broker(user_id)
        if not broker:
            return {"total_margin": 0, "used_margin": 0, "available_margin": 0}
        try:
            engine = await self._get_engine(user_id, broker)
            funds = await engine.get_funds()
            return funds.model_dump()
        except BrokerTokenExpiredError:
            raise
        except (ValueError, RuntimeError, CircuitBreakerError):
            return {"total_margin": 0, "used_margin": 0, "available_margin": 0}

    async def get_runs(self, user_id: str) -> list[dict]:
        data = await async_safe_execute(
            get_supabase().table("strategy_runs").select("*")
            .eq("user_id", user_id).order("created_at", desc=True)
        )
        return data or []

    async def get_token_status(self, user_id: str) -> dict:
        broker = await self.get_active_broker(user_id)
        if not broker:
            return {"status": "unknown", "broker": ""}
        return await get_token_status(user_id, broker)

    async def _get_engine(self, user_id: str, broker: str) -> ExecutionEngine:
        global _engine_cache, _engine_locks
        key = f"{user_id}:{broker}"
        now = time.monotonic()

        stale = [k for k, (_, ts) in _engine_cache.items() if now - ts >= _ENGINE_TTL]
        for k in stale:
            entry = _engine_cache.pop(k, None)
            _engine_locks.pop(k, None)
            if entry:
                asyncio.ensure_future(entry[0].stop())

        entry = _engine_cache.get(key)
        if entry and now - entry[1] < _ENGINE_TTL:
            return entry[0]

        if key not in _engine_locks:
            _engine_locks[key] = asyncio.Lock()

        async with _engine_locks[key]:
            entry = _engine_cache.get(key)
            if entry and now - entry[1] < _ENGINE_TTL:
                return entry[0]

            engine = ExecutionEngine(user_id, broker)
            await engine.start()
            _engine_cache[key] = (engine, time.monotonic())
            return engine
