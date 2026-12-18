import asyncio
import hashlib
import logging
import time
from datetime import UTC, datetime
from typing import Any

from core.db import async_supabase, get_supabase
from core.models import Exchange, InstrumentType, NormalizedOrder, OptionType, OrderResult, OrderSide, OrderStatus, OrderType, ProductType
from core.safe_query import async_safe_single
from execution.audit import log_execution_event, log_validation_failure
from execution.broker_adapter import BrokerExecutionAdapter
from execution.event_bus import execution_event_bus, ExecutionEvent, fire_and_forget
from execution.indeterminate import ORDER_RESULT_UNKNOWN, IndeterminateOrderError
from execution.models import (
    ExecutionRequest,
    ExecutionResult,
    ExecutionState,
    EXECUTION_STATE_TRANSITIONS,
)
from execution.observability import execution_observability
from execution.retry import retry_with_backoff
from execution.validation import validate_order
from risk.manager import risk_manager
from risk.models import RiskDecision

logger = logging.getLogger(__name__)


def _generate_execution_request_id(user_id: str, broker: str, symbol: str, side: str, timestamp: float) -> str:
    raw = f"{user_id}:{broker}:{symbol}:{side}:{timestamp}"
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def _compute_payload_hash(payload: dict) -> str:
    import json
    return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()[:16]


def _empty_req(user_id: str, broker: str) -> ExecutionRequest:
    return ExecutionRequest(user_id=user_id, broker=broker, symbol="", side="", quantity=0, source="system")


def _transition_allowed(current: ExecutionState, target: ExecutionState) -> bool:
    allowed = EXECUTION_STATE_TRANSITIONS.get(current, set())
    return target in allowed


class ExecutionManager:
    _instance = None
    _adapter_locks: dict[str, asyncio.Lock] = {}
    _adapter_locks_lock = asyncio.Lock()
    _MAX_ADAPTER_LOCKS = 10_000
    _MAX_ADAPTERS = 10_000

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._initialized = False
        return cls._instance

    def __init__(self):
        if self._initialized:
            return
        self._initialized = True
        self._adapters: dict[str, Any] = {}

    async def place_order(self, req: ExecutionRequest) -> ExecutionResult:
        exec_start = time.monotonic()
        request_id = req.execution_request_id or _generate_execution_request_id(
            req.user_id, req.broker, req.symbol, req.side, time.time(),
        )

        if not req.execution_request_id:
            req.execution_request_id = request_id

        order = self._build_normalized_order(req)
        if not order:
            return ExecutionResult(
                success=False, execution_request_id=request_id,
                state=ExecutionState.FAILED, message="Failed to build order",
                error_code="ORDER_BUILD_FAILED",
            )

        state = ExecutionState.NEW
        result = ExecutionResult(execution_request_id=request_id)
        payload = {}

        try:
            state = ExecutionState.VALIDATED
            validation = await validate_order(order, req.user_id)

            if not validation.valid:
                state = ExecutionState.REJECTED
                execution_observability.record_validation_failure()
                payload = order.model_dump(mode="json")
                await log_validation_failure(req.user_id, req.broker, validation.errors, payload)
                self._publish_event("OrderRejected", request_id, req, state, message="Validation failed")
                return ExecutionResult(
                    success=False, execution_request_id=request_id,
                    state=ExecutionState.REJECTED, message="Validation failed",
                    error_code="VALIDATION_FAILED",
                )

            risk_result = await risk_manager.evaluate(req)
            if risk_result.decision == RiskDecision.REJECTED:
                state = ExecutionState.REJECTED
                execution_observability.record_validation_failure()
                payload = order.model_dump(mode="json")
                await log_validation_failure(req.user_id, req.broker, [risk_result.message], payload)
                self._publish_event("OrderRejected", request_id, req, state, message=risk_result.message)
                return ExecutionResult(
                    success=False, execution_request_id=request_id,
                    state=ExecutionState.REJECTED, message=risk_result.message,
                    error_code="RISK_REJECTED",
                )

            state = ExecutionState.SENT
            adapter_broker = "paper" if req.is_paper else req.broker
            adapter = await self._get_adapter(req.user_id, adapter_broker)
            if not adapter:
                state = ExecutionState.FAILED
                self._publish_event("OrderFailed", request_id, req, state, message="Broker not available")
                return ExecutionResult(
                    success=False, execution_request_id=request_id,
                    state=ExecutionState.FAILED, message="Broker not available",
                    error_code="BROKER_UNAVAILABLE",
                )

            order_inserted = await self._insert_order_atomic(order)
            if order_inserted is None:
                execution_observability.record_duplicate_prevented()
                existing = await self._check_existing_order(request_id)
                if existing:
                    return ExecutionResult(
                        success=True,
                        execution_request_id=request_id,
                        broker_order_id=existing.get("broker_order_id", ""),
                        state=ExecutionState.FILLED if existing.get("status") == "FILLED" else ExecutionState.PENDING,
                        message="DUPLICATE_REQUEST",
                    )
                logger.error("Order insert returned None and no existing order found for %s", request_id)
                return ExecutionResult(
                    success=False,
                    execution_request_id=request_id,
                    broker_order_id="",
                    state=ExecutionState.FAILED,
                    message="Order insert failed — unknown error",
                    error_code="INSERT_FAILED",
                )

            broker_result = await self._execute_with_retry(adapter, order, request_id)

            elapsed_ms = round((time.monotonic() - exec_start) * 1000, 2)

            if broker_result.success:
                is_partial = broker_result.status in ("partially_filled", "PARTIALLY_FILLED")
                is_filled = broker_result.status in ("filled", "traded", "complete", "completed", "FILLED", "TRADED", "COMPLETE", "COMPLETED")
                if is_partial:
                    state = ExecutionState.PARTIALLY_FILLED
                    order.status = OrderStatus.PARTIALLY_FILLED
                elif is_filled:
                    state = ExecutionState.FILLED
                    order.status = OrderStatus.FILLED
                else:
                    state = ExecutionState.PENDING
                    order.status = OrderStatus.PENDING
                order.broker_order_id = broker_result.broker_order_id
                if broker_result.filled_qty is not None:
                    order.filled_quantity = broker_result.filled_qty
                if broker_result.avg_price:
                    order.average_price = broker_result.avg_price
                await self._update_order_in_db(order, req.user_id, broker_result.broker_order_id, status=order.status)

                execution_observability.record_order_placed()
                execution_observability.record_latency(elapsed_ms, req.broker)
                event_type = "OrderPartiallyFilled" if is_partial else "OrderPlaced"
                self._publish_event(event_type, request_id, req, state, message="Order placed successfully")
                try:
                    from portfolio.manager import portfolio_manager as _pm
                    fire_and_forget(_pm.refresh(req.user_id, req.broker))
                except Exception as e:
                    logger.warning("Portfolio refresh fire-and-forget failed: %s", e)

                await log_execution_event(
                    user_id=req.user_id, broker=req.broker, action="placed",
                    execution_request_id=request_id, broker_order_id=broker_result.broker_order_id,
                    symbol=req.symbol, side=req.side, quantity=req.quantity, price=req.price,
                    latency_ms=elapsed_ms, status=order.status.value, message="Order placed successfully",
                    payload=payload, result={"broker_order_id": broker_result.broker_order_id},
                )

                result = ExecutionResult(
                    success=True, execution_request_id=request_id,
                    broker_order_id=broker_result.broker_order_id,
                    state=state, message="Order placed successfully",
latency_ms=elapsed_ms,
                    filled_qty=broker_result.filled_qty or 0,
                    avg_price=broker_result.avg_price or 0.0,
                )
            else:
                state = ExecutionState.REJECTED
                execution_observability.record_order_failed()
                execution_observability.record_broker_error(req.broker)
                self._publish_event("OrderRejected", request_id, req, state, message=broker_result.message)

                await log_execution_event(
                    user_id=req.user_id, broker=req.broker, action="failed",
                    execution_request_id=request_id, symbol=req.symbol, side=req.side,
                    quantity=req.quantity, price=req.price, latency_ms=elapsed_ms,
                    status="rejected", message=broker_result.message,
                    payload=payload, result={"error": broker_result.message},
                )

                result = ExecutionResult(
                    success=False, execution_request_id=request_id,
                    state=ExecutionState.REJECTED, message=broker_result.message,
                    latency_ms=elapsed_ms,
                    # Carried through. The OMS branches on this flag before it looks at the
                    # state, so an indeterminate result is not mistaken for a rejection. It
                    # has to survive this conversion: `place_order` returns an
                    # `ExecutionResult`, so a flag set only on `OrderResult` never arrives.
                    indeterminate=broker_result.indeterminate,
                    error_code=(broker_result.error_code or "ORDER_REJECTED"),
                )

        except Exception as e:
            elapsed_ms = round((time.monotonic() - exec_start) * 1000, 2)
            state = ExecutionState.FAILED
            execution_observability.record_order_failed()
            execution_observability.record_broker_error(req.broker)
            self._publish_event("OrderFailed", request_id, req, state, message=str(e))

            await log_execution_event(
                user_id=req.user_id, broker=req.broker, action="error",
                execution_request_id=request_id, symbol=req.symbol, side=req.side,
                quantity=req.quantity, price=req.price, latency_ms=elapsed_ms,
                status="failed", message=str(e), payload=payload,
            )

            result = ExecutionResult(
                success=False, execution_request_id=request_id,
                state=ExecutionState.FAILED, message=str(e),
                error_code="EXECUTION_FAILED", latency_ms=elapsed_ms,
            )

        return result

    async def modify_order(self, req: ExecutionRequest, order_id: str, changes: dict) -> ExecutionResult:
        exec_start = time.monotonic()
        request_id = _generate_execution_request_id(req.user_id, req.broker, f"modify:{order_id}", "", time.time())

        try:
            adapter = await self._get_adapter(req.user_id, req.broker)
            if not adapter:
                return ExecutionResult(
                    success=False, execution_request_id=request_id,
                    state=ExecutionState.FAILED, message="Broker not available",
                )

            broker_result, attempts, _ = await retry_with_backoff(
                "modify_order", adapter.modify_order, order_id, changes
            )
            if attempts:
                execution_observability.record_retry()

            elapsed_ms = round((time.monotonic() - exec_start) * 1000, 2)

            if broker_result.success:
                self._publish_event("OrderModified", request_id, req, ExecutionState.SENT, message="Order modified")
                execution_observability.record_latency(elapsed_ms, req.broker)
            else:
                self._publish_event("OrderFailed", request_id, req, ExecutionState.FAILED, message=broker_result.message)
                execution_observability.record_broker_error(req.broker)

            await log_execution_event(
                user_id=req.user_id, broker=req.broker, action="modified",
                execution_request_id=request_id, broker_order_id=order_id,
                latency_ms=elapsed_ms, status="modified" if broker_result.success else "failed",
                message=broker_result.message, payload={"changes": changes},
                result={"success": broker_result.success},
            )

            return ExecutionResult(
                success=broker_result.success, execution_request_id=request_id,
                broker_order_id=order_id, message=broker_result.message,
                latency_ms=elapsed_ms,
            )

        except Exception as e:
            elapsed_ms = round((time.monotonic() - exec_start) * 1000, 2)
            execution_observability.record_broker_error(req.broker)
            self._publish_event("OrderFailed", request_id, req, ExecutionState.FAILED, message=str(e))
            return ExecutionResult(
                success=False, execution_request_id=request_id,
                state=ExecutionState.FAILED, message=str(e),
                error_code="MODIFY_FAILED", latency_ms=elapsed_ms,
            )

    async def cancel_order(self, req: ExecutionRequest, order_id: str) -> ExecutionResult:
        exec_start = time.monotonic()
        request_id = _generate_execution_request_id(req.user_id, req.broker, f"cancel:{order_id}", "", time.time())

        try:
            adapter = await self._get_adapter(req.user_id, req.broker)
            if not adapter:
                return ExecutionResult(
                    success=False, execution_request_id=request_id,
                    state=ExecutionState.FAILED, message="Broker not available",
                )

            broker_result, attempts, _ = await retry_with_backoff(
                "cancel_order", adapter.cancel_order, order_id
            )
            if attempts:
                execution_observability.record_retry()

            elapsed_ms = round((time.monotonic() - exec_start) * 1000, 2)

            if broker_result.success:
                self._publish_event("OrderCancelled", request_id, req, ExecutionState.CANCELLED, message="Order cancelled")
            else:
                self._publish_event("OrderFailed", request_id, req, ExecutionState.FAILED, message=broker_result.message)
                execution_observability.record_broker_error(req.broker)

            await log_execution_event(
                user_id=req.user_id, broker=req.broker, action="cancelled",
                execution_request_id=request_id, broker_order_id=order_id,
                latency_ms=elapsed_ms, status="cancelled" if broker_result.success else "failed",
                message=broker_result.message,
            )

            return ExecutionResult(
                success=broker_result.success, execution_request_id=request_id,
                broker_order_id=order_id, message=broker_result.message,
                latency_ms=elapsed_ms,
            )

        except Exception as e:
            elapsed_ms = round((time.monotonic() - exec_start) * 1000, 2)
            return ExecutionResult(
                success=False, execution_request_id=request_id,
                state=ExecutionState.FAILED, message=str(e),
                error_code="CANCEL_FAILED", latency_ms=elapsed_ms,
            )

    async def square_off(self, user_id: str, broker: str, symbol: str) -> ExecutionResult:
        adapter = await self._get_adapter(user_id, broker)
        if not adapter:
            return ExecutionResult(success=False, message="Broker not available", state=ExecutionState.FAILED)

        positions = await adapter.get_positions()
        target_position = None
        for p in positions:
            if p.symbol == symbol and p.quantity != 0:
                target_position = p
                break

        if not target_position:
            return ExecutionResult(success=False, message=f"No open position for {symbol}", state=ExecutionState.REJECTED)

        side = "SELL" if target_position.quantity > 0 else "BUY"
        qty = abs(target_position.quantity)

        req = ExecutionRequest(
            user_id=user_id, broker=broker, symbol=symbol,
            exchange=target_position.exchange.value if hasattr(target_position.exchange, "value") else "NSE",
            side=side, order_type="MARKET", product="INTRADAY",
            quantity=qty, source="square_off",
        )
        return await self.place_order(req)

    async def exit_all(self, user_id: str, broker: str) -> list[ExecutionResult]:
        adapter = await self._get_adapter(user_id, broker)
        if not adapter:
            return [ExecutionResult(success=False, message="Broker not available", state=ExecutionState.FAILED)]

        positions = await adapter.get_positions()
        results = []
        for p in positions:
            if p.quantity == 0:
                continue
            side = "SELL" if p.quantity > 0 else "BUY"
            qty = abs(p.quantity)
            req = ExecutionRequest(
                user_id=user_id, broker=broker, symbol=p.symbol,
                exchange=p.exchange.value if hasattr(p.exchange, "value") else "NSE",
                side=side, order_type="MARKET", product="INTRADAY",
                quantity=qty, source="exit_all",
            )
            result = await self.place_order(req)
            results.append(result)

        return results

    async def get_order_status(self, user_id: str, broker: str, order_id: str) -> NormalizedOrder | None:
        adapter = await self._get_adapter(user_id, broker)
        if not adapter:
            return None
        return await adapter.get_order(order_id)

    async def sync_positions(self, user_id: str, broker: str) -> list:
        adapter = await self._get_adapter(user_id, broker)
        if not adapter:
            return []
        positions = await adapter.get_positions()
        try:
            supabase = get_supabase()
            for p in positions:
                data = {
                    "user_id": user_id,
                    "broker": broker,
                    "symbol": p.symbol,
                    "exchange": p.exchange.value if hasattr(p.exchange, "value") else "NSE",
                    "quantity": p.quantity,
                    "buy_quantity": p.buy_quantity,
                    "sell_quantity": p.sell_quantity,
                    "average_buy_price": p.average_buy_price,
                    "average_sell_price": p.average_sell_price,
                    "unrealised_pnl": p.unrealised_pnl,
                    "realised_pnl": p.realised_pnl,
                    "m2m": p.m2m,
                    "product": p.product.value if hasattr(p.product, "value") else "INTRADAY",
                    "updated_at": datetime.now(UTC).isoformat(),
                }
                await async_supabase(lambda: supabase.table("positions_snapshot").upsert(
                    data, on_conflict=["user_id", "broker", "symbol"]
                ).execute())
            self._publish_event("PositionUpdated", "", _empty_req(user_id, broker), ExecutionState.FILLED, message=f"Synced {len(positions)} positions")
        except Exception as e:
            logger.error("Failed to sync positions: %s", e)
        return positions

    async def get_orders(self, user_id: str, broker: str) -> list[NormalizedOrder]:
        adapter = await self._get_adapter(user_id, broker)
        if not adapter:
            return []
        return await adapter.get_orders()

    async def _get_adapter(self, user_id: str, broker: str) -> BrokerExecutionAdapter | None:
        key = f"{user_id}:paper" if broker == "paper" else f"{user_id}:{broker}"
        async with self._adapter_locks_lock:
            if key not in self._adapter_locks:
                if len(self._adapter_locks) >= self._MAX_ADAPTER_LOCKS:
                    self._adapter_locks.pop(next(iter(self._adapter_locks)))
                self._adapter_locks[key] = asyncio.Lock()
            lock = self._adapter_locks[key]

        async with lock:
            if key in self._adapters:
                adapter = self._adapters[key]
                health = await adapter.health()
                if health.get("authenticated"):
                    return adapter

            if broker == "paper":
                from paper.paper_broker import get_paper_broker
                adapter = get_paper_broker(user_id)
            else:
                adapter = BrokerExecutionAdapter(user_id, broker)
            connected = await adapter.connect()
            if connected:
                if len(self._adapters) >= self._MAX_ADAPTERS:
                    self._adapters.pop(next(iter(self._adapters)))
                self._adapters[key] = adapter
                return adapter
            return None

    async def _execute_with_retry(self, adapter: BrokerExecutionAdapter, order: NormalizedOrder, request_id: str) -> OrderResult:
        try:
            result, attempts, elapsed = await retry_with_backoff(
                "place_order", adapter.place_order, order,
            )
            if attempts > 0:
                execution_observability.record_retry()
            return result
        except IndeterminateOrderError as e:
            # Preserved rather than flattened. This used to fall into the generic
            # `except Exception` below and become `OrderResult(success=False)`, which the
            # OMS read as "the broker refused" and retried. It is not a refusal: nobody
            # knows. Reconciliation decides.
            logger.error("Indeterminate place_order for %s: %s", request_id, e)
            return OrderResult(
                success=False, indeterminate=True,
                error_code=ORDER_RESULT_UNKNOWN, message=str(e),
            )
        except Exception as e:
            logger.error("All retry attempts failed for %s: %s", request_id, e)
            return OrderResult(success=False, message=str(e))

    @staticmethod
    def _fill_option_fields(req: ExecutionRequest) -> None:
        """Fill strike, expiry and CE/PE from the Fyers symbol when an option order lacks them.

        The orders table requires all three for OPT rows, and strategies send only the
        symbol, so every strategy option order was rejected at insert (Dec 17).
        """
        if (req.instrument_type or "").upper() != "OPT":
            return
        if req.strike_price and req.expiry_date and req.option_type:
            return
        from market.fyers_symbols import parse_option_symbol

        parts = parse_option_symbol(req.symbol)
        if not parts:
            return
        if not req.strike_price:
            req.strike_price = parts["strike"]
        if not req.expiry_date:
            req.expiry_date = parts["expiry"].isoformat()
        if not req.option_type:
            req.option_type = parts["option_type"]

    def _build_normalized_order(self, req: ExecutionRequest) -> NormalizedOrder | None:
        self._fill_option_fields(req)
        try:
            return NormalizedOrder(
                symbol=req.symbol,
                exchange=Exchange(req.exchange),
                side=OrderSide(req.side),
                order_type=OrderType(req.order_type),
                product=ProductType(req.product),
                quantity=req.quantity,
                price=req.price,
                trigger_price=req.trigger_price,
                disclosed_quantity=req.disclosed_quantity,
                validity=req.validity,
                instrument_type=InstrumentType(req.instrument_type),
                strike_price=req.strike_price,
                expiry_date=req.expiry_date,
                option_type=OptionType(req.option_type) if req.option_type else None,
                strategy_id=req.strategy_id,
                source=req.source,
                user_id=req.user_id,
                broker=req.broker,
                client_order_id=req.execution_request_id or "",
                is_paper=req.is_paper,
                reason=req.reason or "",
            )
        except Exception as e:
            logger.error("Failed to build order: %s", e)
            return None

    async def _check_existing_order(self, request_id: str) -> dict | None:
        try:
            supabase = get_supabase()
            return await async_safe_single(
                supabase.table("orders")
                .select("*")
                .eq("client_order_id", request_id)
            )
        except Exception:
            return None

    async def _insert_order_atomic(self, order: NormalizedOrder) -> dict | None:
        try:
            supabase = get_supabase()
            data = order.model_dump(mode="json")
            for field in ("id", "run_id", "signal_id", "validity", "disclosed_quantity"):
                val = data.get(field)
                if val is None or val == "" or val == 0:
                    data.pop(field, None)
            if not data.get("client_order_id"):
                data["client_order_id"] = order.client_order_id or _generate_execution_request_id(order.user_id or "", order.broker or "", order.symbol, order.side.value if order.side else "", time.time())
            result = await async_supabase(
                lambda: supabase.table("orders").insert(data).execute()
            )
            if result.data:
                return result.data[0]
            return None
        except Exception as e:
            logger.error("Failed to insert order atomically: %s", e)
            return None

    async def _log_order(self, user_id: str, order: NormalizedOrder) -> None:
        try:
            supabase = get_supabase()
            data = order.model_dump(mode="json")
            for field in ("id", "run_id", "signal_id", "validity", "disclosed_quantity"):
                val = data.get(field)
                if val is None or val == "" or val == 0:
                    del data[field]
            await async_supabase(lambda: supabase.table("orders").insert(data).execute())
        except Exception as e:
            logger.error("Failed to log order: %s", e)

    async def _update_order_in_db(self, order: NormalizedOrder, user_id: str, broker_order_id: str, status: OrderStatus = OrderStatus.PENDING) -> None:
        try:
            supabase = get_supabase()
            update_data = {
                "broker_order_id": broker_order_id,
                "status": status.value,
                "filled_at": datetime.now(UTC).isoformat() if status in (OrderStatus.FILLED, OrderStatus.PARTIALLY_FILLED) else None,
            }
            if order.filled_quantity is not None:
                update_data["filled_quantity"] = order.filled_quantity
            if order.average_price:
                update_data["average_price"] = order.average_price
                if order.filled_quantity:
                    update_data["total_value"] = round(order.average_price * order.filled_quantity, 2)
            await async_supabase(lambda: supabase.table("orders").update(update_data).eq("user_id", user_id).eq("client_order_id", order.client_order_id).execute())
        except Exception as e:
            logger.error("Failed to update order in DB: %s", e)

    def _publish_event(self, event_type: str, request_id: str, req: ExecutionRequest, state: ExecutionState, message: str = "") -> None:
        event = ExecutionEvent(
            event_type=event_type,
            execution_request_id=request_id,
            user_id=req.user_id,
            broker=req.broker,
            symbol=req.symbol,
            side=req.side,
            state=state,
            message=message,
            payload=req.model_dump(mode="json"),
        )
        fire_and_forget(execution_event_bus.publish(event))
