import asyncio
import logging
import time
from datetime import UTC, datetime

from core.db import get_supabase
from core.models import (
    Exchange, Funds, NormalizedOrder,
    OrderResult, OrderSide, OrderStatus, OrderType, Position, ProductType,
)
from execution.event_bus import execution_event_bus, ExecutionEvent, fire_and_forget
from execution.models import BrokerCapabilities
from paper.fill_engine import FillEngine
from paper.models import (
    PaperAccount,
    PaperConfig,
    PaperFill,
    PaperOrderStatus,
    PaperPosition,
)
from paper.observability import paper_metrics

logger = logging.getLogger(__name__)

PAPER_BROKER = "paper"

_paper_broker_instances: dict[str, "PaperBroker"] = {}


def get_paper_broker(user_id: str) -> "PaperBroker":
    if user_id not in _paper_broker_instances:
        _paper_broker_instances[user_id] = PaperBroker(user_id)
    return _paper_broker_instances[user_id]


class PaperBroker:
    def __init__(self, user_id: str):
        self.user_id = user_id
        self.broker = PAPER_BROKER
        self._config = PaperConfig()
        self._fill_engine = FillEngine(self._config)
        self._orders: dict[str, dict] = {}
        self._positions: dict[str, PaperPosition] = {}
        self._account = PaperAccount(user_id=user_id)
        self._authenticated = False
        self._connected = False
        self._order_counter = 0
        #: Guards `_positions`, `_orders` and the account margin against the rebuild in
        #: `_restore_positions`, which replaces all three. See that method.
        self._positions_lock = asyncio.Lock()

    async def _ensure_quote(self, symbol: str) -> None:
        try:
            from market.cache import market_cache
            from market.live_quotes import live_ltps

            prices = await live_ltps([symbol], user_id=self.user_id)
            if prices.get(symbol, 0) > 0:
                logger.info("Paper quote primed for %s: %.2f", symbol, prices[symbol])
                return
        except Exception as e:
            logger.warning("Paper quote priming failed for %s: %s", symbol, e)

        # Yahoo fallback, the same provider `GET /marketdata/quote` uses to fill whatever the
        # broker did not price.
        #
        # Without it the only sources were the in-process cache and Fyers, so a tenant with no
        # broker token — every paper-only user, and any user whose token has expired — got a fill at
        # **price zero**. `execution_engine/trades.py` then skipped the trade for exactly that reason,
        # so the order was recorded as FILLED with `average_price = 0` while no position was ever
        # created: an audit trail claiming a fill that never happened, at no price.
        #
        # Yahoo prices are real market data, not a substitute or a simulation, so using them here is
        # the same trade the quote route already makes — broker first, Yahoo for the rest. It is not
        # a way to make an unfillable order fill: if neither source has a price the order still goes
        # out unfilled, which is the honest outcome.
        try:
            from providers.yahoo import fetch_quotes
            yq = await fetch_quotes([symbol])
            if yq:
                last = getattr(yq[0], "last_price", 0) or 0
                if last > 0:
                    market_cache.put_quote(symbol, yq[0].model_dump(mode="json"))
                    logger.info("Paper quote for %s from Yahoo: %.2f", symbol, last)
        except Exception as e:
            logger.warning("Yahoo fallback for paper quote %s failed: %s", symbol, e)

    async def connect(self) -> bool:
        self._authenticated = True
        self._connected = True
        self._reset_account()
        await self._restore_positions()
        logger.info("PaperBroker connected for user %s (capital: %.2f)", self.user_id, self._config.initial_capital)
        return True

    def _reset_account(self) -> None:
        """Put the account back to freshly-funded capital.

        `used_margin` was the field this never touched, so it only ever grew. `_update_account`
        adds every fill's gross to it and then recomputes
        `available_margin = total_margin - used_margin` -- and `total_margin` *is* reset here,
        to the full starting capital. Every reconnect therefore re-applied the whole historical
        book of fills against a full tank of capital, and the account walked toward negative.

        Measured, not reasoned: 4 FILLED 1-lot NIFTY rows, restoring 9 times, gives
        `used_margin` 828,000 against a 500,000 account, `available_margin` -328,000, and from
        then on `_check_margin` rejects every paper order with "Insufficient margin" -- the
        account is over-committed by 2,000 lots it never traded.

        Reconnects are routine, not rare. `execution/recovery.py:reconcile_pending_orders()`
        calls `connect()` once per pending order at startup, `reconciliation.py` once per
        stored credential, and `BrokerExecutionAdapter._handle_token_expiry_and_retry` calls it
        again mid-order whenever a token looks expired.
        """
        self._account = PaperAccount(
            user_id=self.user_id,
            initial_capital=self._config.initial_capital,
            total_margin=self._config.initial_capital,
            available_margin=self._config.initial_capital,
            current_value=self._config.initial_capital,
        )

    async def _restore_positions(self) -> None:
        """Rebuild positions, orders and account from the persisted FILLED orders.

        Everything this method replays is reset first -- `self._positions`, `self._orders` and
        the margin the replay accumulates (`_reset_account`). A restore that only replaced
        positions while *adding* to the account is not idempotent, and idempotence is the whole
        requirement here: `connect()` reaches this method many times per process, and a second
        pass must produce the same account as the first, not a larger one.

        The lock serialises restores against each other *and* against live fills. It is held by
        `place_order` around its position mutation too, because the rebuild rebinds
        `self._positions`: a fill that landed on the outgoing dict while a restore was awaiting
        its query would otherwise be discarded, and the user would watch a position they could
        see in their order history vanish.

        What this lock does *not* do is prevent a double restore. There is no suspension point
        between the rebind and the end of the replay loop, so two restores cannot interleave
        inside it; `scripts/probe_restore_interleaving.py` measures the locked and unlocked
        paths as identical. An earlier version of this method claimed otherwise -- that two
        concurrent restores doubled every holding -- and the claim was never reproduced. The
        "two restores in the same second" in the startup log is `reconcile_pending_orders()`
        calling `connect()` once per pending order, not a race.
        """
        async with self._positions_lock:
            await self._restore_positions_locked()

    @staticmethod
    def _one_row_per_fill(rows: list[dict]) -> list[dict]:
        """Collapse duplicate audit rows for a single fill.

        The restore sums `filled_quantity` over whatever rows it finds, so two rows describing
        one fill replay as two fills and the holding comes back twice the audit trail. `orders`
        has more than one writer -- the paper broker's `_persist_order` and
        `execution/manager._insert_order_atomic` both write it -- and it has carried partial
        unique indexes that cannot be used as an ON CONFLICT target, so a writer landing
        outside that delete-then-insert sequence is a matter of when, not whether.

        **Not the measured cause of a doubling.** Driven end to end, three paper fills through
        the real `ExecutionManager.place_order` produce three rows, one per `broker_order_id`:
        `place_order` sets `req.execution_request_id` before building the order, so both
        writers use the same `client_order_id` and `_persist_order`'s delete collapses them.
        An earlier claim that this was the doubling was wrong, and came from a probe that built
        `NormalizedOrder` by hand with `client_order_id=""` -- a state the real path does not
        reach. This stays as a guard on a multi-writer table, not as a fix for a measurement.

        The key is the one `execution_engine/trades.py` already uses, so both ledgers agree on
        what counts as one fill: identical broker order id, quantity and price. Two genuine
        partial fills of the same order differ in quantity or price and are both kept.
        """
        seen: set[tuple] = set()
        unique: list[dict] = []
        for row in rows:
            key = (
                row.get("broker_order_id", ""),
                row.get("filled_quantity", row.get("quantity", 0)),
                row.get("average_price", 0.0),
            )
            if key in seen:
                continue
            seen.add(key)
            unique.append(row)
        if len(unique) != len(rows):
            logger.warning(
                "Paper restore: collapsed %d duplicate audit rows to %d distinct fills",
                len(rows) - len(unique), len(unique),
            )
        return unique

    async def _restore_positions_locked(self) -> None:
        try:
            from core.db import get_supabase
            from core.safe_query import async_safe_execute
            supabase = get_supabase()
            rows = await async_safe_execute(
                supabase.table("orders")
                .select("*")
                .eq("user_id", self.user_id)
                .eq("broker", PAPER_BROKER)
                .eq("status", "FILLED")
                .order("created_at")
            )
            if not rows:
                return
            rows = self._one_row_per_fill(rows)

            self._positions = {}
            self._orders = {}
            self._reset_account()

            for row in rows:
                order = NormalizedOrder(
                    symbol=row.get("symbol", ""),
                    exchange=Exchange(row.get("exchange", "NSE")),
                    side=OrderSide(row.get("side", "BUY")),
                    order_type=OrderType(row.get("order_type", "MARKET")),
                    product=ProductType(row.get("product", "INTRADAY")),
                    quantity=row.get("quantity", 0),
                    price=row.get("price", 0.0),
                    trigger_price=row.get("trigger_price"),
                    broker=PAPER_BROKER,
                    broker_order_id=row.get("broker_order_id", ""),
                    filled_quantity=row.get("filled_quantity", 0),
                    average_price=row.get("average_price", 0.0),
                    user_id=self.user_id,
                    is_paper=True,
                    status=OrderStatus.FILLED,
                )
                fill = PaperFill(
                    filled_quantity=order.filled_quantity or order.quantity,
                    filled_price=order.average_price or order.price or 0,
                    order_id=order.broker_order_id or "",
                )
                self._update_position(order, fill)
                self._update_account(order, fill)
                order_id = order.broker_order_id or order.client_order_id or str(int(time.time()))
                self._orders[order_id] = {
                    "order": order,
                    "status": PaperOrderStatus.FILLED,
                    "fills": [fill],
                    "created_at": datetime.now(UTC),
                }
            logger.info(
                "Restored %d filled orders, %d positions for paper user %s",
                len(self._orders), len(self._positions), self.user_id,
            )
        except Exception as e:
            logger.error("Failed to restore paper positions for user %s: %s", self.user_id, e)

    async def disconnect(self):
        self._authenticated = False
        self._connected = False
        logger.info("PaperBroker disconnected for user %s", self.user_id)

    async def health(self) -> dict:
        return {
            "broker": PAPER_BROKER,
            "authenticated": self._authenticated,
            "connected": self._connected,
            "paper": True,
            "capital": self._account.initial_capital,
            "available_margin": self._account.available_margin,
        }

    def capabilities(self) -> BrokerCapabilities:
        return BrokerCapabilities(
            broker=PAPER_BROKER,
            supports_orders=True,
            supports_modify=True,
            supports_cancel=True,
            supports_bracket=False,
            supports_cover=False,
            supports_gtt=False,
            supports_websocket=False,
            supports_option_chain=False,
            supports_positions=True,
            supports_holdings=True,
        )

    async def place_order(self, order: NormalizedOrder) -> OrderResult:
        start = time.monotonic()
        self._order_counter += 1
        order_id = f"paper_{self._order_counter}_{int(time.time())}"
        order.broker_order_id = order_id
        order.broker = PAPER_BROKER
        # A paper order is paper and belongs to this account, whoever built it. Orders from a
        # strategy deploy arrive without either, and were stored as live orders of no user,
        # so nothing could find them again to square them off.
        order.is_paper = True
        if not order.user_id:
            order.user_id = self.user_id

        await asyncio.sleep(self._config.broker_delay_ms / 1000)

        if not await self._check_margin(order):
            paper_metrics.record_rejected()
            return OrderResult(
                success=False, broker_order_id=order_id, order=order,
                message="Insufficient margin", status="rejected",
            )

        await self._ensure_quote(order.symbol)
        fill = await self._fill_engine.simulate_fill(order, self.user_id)

        if fill.filled_quantity <= 0:
            self._orders[order_id] = {
                "order": order, "status": PaperOrderStatus.PENDING, "fills": [],
                "created_at": datetime.now(UTC),
            }
            paper_metrics.record_order()
            self._publish_event("PaperOrderPending", order, order_id, fill)
            return OrderResult(
                success=True, broker_order_id=order_id, order=order,
                message="Order pending (limit/stop not triggered)", status="pending",
            )

        is_partial = fill.filled_quantity < order.quantity
        order.status = OrderStatus.PARTIALLY_FILLED if is_partial else OrderStatus.FILLED
        order.filled_quantity = fill.filled_quantity
        order.average_price = fill.filled_price
        order.filled_at = datetime.now(UTC)

        # One critical section, and `_persist_order` is inside it on purpose. The restore
        # rebuilds from the database, so a fill is only safe from a rebuild that has already
        # written its row -- otherwise the restore cannot see it and the position it rebuilds
        # has no unit that the user can find in their order history. Holding the lock across
        # the write makes the two orders total:
        #
        #   restore first -> rebuild, then the fill applies on top  (fill wins)
        #   fill first    -> row persisted, then the rebuild reads it (restore wins)
        #
        # With the write outside the lock there is a third outcome: the fill lands in memory,
        # the rebuild then rebinds `self._positions`, and the unit goes with the old dict.
        async with self._positions_lock:
            self._update_position(order, fill)
            self._update_account(order, fill)
            self._orders[order_id] = {
                "order": order, "status": PaperOrderStatus.FILLED, "fills": [fill],
                "created_at": datetime.now(UTC),
            }
            self._persist_order(order, fill)

        paper_metrics.record_fill()

        elapsed_ms = (time.monotonic() - start) * 1000
        event_type = "PaperOrderPartiallyFilled" if is_partial else "PaperOrderFilled"
        self._publish_event(event_type, order, order_id, fill)

        state = "partially_filled" if is_partial else "filled"
        return OrderResult(
            success=True, broker_order_id=order_id, order=order,
            message=f"Paper order {'partially filled' if is_partial else 'filled'} {fill.filled_quantity} @ {fill.filled_price:.2f}",
            status=state, filled_qty=fill.filled_quantity, avg_price=fill.filled_price,
        )

    async def modify_order(self, order_id: str, changes: dict) -> OrderResult:
        existing = self._orders.get(order_id)
        if not existing:
            return OrderResult(success=False, message="Order not found")

        order = existing["order"]
        if "quantity" in changes:
            order.quantity = changes["quantity"]
        if "price" in changes:
            order.price = changes["price"]
        if "trigger_price" in changes:
            order.trigger_price = changes["trigger_price"]

        return OrderResult(success=True, broker_order_id=order_id, order=order, message="Order modified")

    async def cancel_order(self, order_id: str) -> OrderResult:
        existing = self._orders.get(order_id)
        if not existing:
            return OrderResult(success=False, message="Order not found")

        existing["status"] = PaperOrderStatus.CANCELLED
        paper_metrics.record_cancelled()
        self._publish_event("PaperOrderRejected", existing["order"], order_id)
        return OrderResult(success=True, broker_order_id=order_id, message="Order cancelled")

    async def get_order(self, order_id: str) -> NormalizedOrder | None:
        existing = self._orders.get(order_id)
        return existing["order"] if existing else None

    async def get_orders(self) -> list[NormalizedOrder]:
        return [o["order"] for o in self._orders.values()]

    async def get_orderbook(self) -> list[NormalizedOrder]:
        return await self.get_orders()

    async def get_positions(self) -> list:
        """Positions marked to the market's real last price.

        This used to move each price by ``random.uniform(-1.5%, +1.5%)`` on every read
        during market hours, so paper P&L was noise. Now the live feed prices it; a
        symbol with no price keeps its last known value.
        """
        from market.live_quotes import live_ltps

        symbols = [s for s, p in self._positions.items() if p.quantity != 0]
        pending = [o["order"].symbol for o in self._orders.values()
                   if o.get("status") == PaperOrderStatus.PENDING]
        prices = await live_ltps(symbols + pending, user_id=self.user_id) if (symbols or pending) else {}
        await self.process_pending_orders(prices)
        positions = []
        for symbol, pos in self._positions.items():
            price = prices.get(symbol)
            if price and price > 0 and pos.quantity != 0:
                pos.last_price = round(float(price), 2)
                if pos.quantity > 0:
                    pos.unrealised_pnl = pos.quantity * (pos.last_price - pos.average_buy_price)
                else:
                    pos.unrealised_pnl = abs(pos.quantity) * (pos.average_sell_price - pos.last_price)
                pos.m2m = pos.realised_pnl + pos.unrealised_pnl
            positions.append(self._to_position_model(pos))
        return positions

    async def process_pending_orders(self, prices: dict[str, float] | None = None) -> int:
        """Fill resting LIMIT / SL orders whose price the market has reached.

        Without this a pending paper order stayed pending for ever: nothing re-checked
        it after placement. Returns how many orders filled.
        """
        filled = 0
        pending = [(oid, o) for oid, o in list(self._orders.items())
                   if o.get("status") == PaperOrderStatus.PENDING]
        if not pending:
            return 0
        if prices is None:
            from market.live_quotes import live_ltps

            prices = await live_ltps([o["order"].symbol for _, o in pending], user_id=self.user_id)
        from market.cache import market_cache

        for order_id, entry in pending:
            order = entry["order"]
            price = (prices or {}).get(order.symbol)
            if not price or price <= 0:
                continue
            market_cache.put_quote(order.symbol, {"last_price": price, "ltp": price})
            fill = await self._fill_engine._price_based_fill(order)
            if fill.filled_quantity <= 0:
                continue
            is_partial = fill.filled_quantity < order.quantity
            order.status = OrderStatus.PARTIALLY_FILLED if is_partial else OrderStatus.FILLED
            order.filled_quantity = fill.filled_quantity
            order.average_price = fill.filled_price
            order.filled_at = datetime.now(UTC)
            async with self._positions_lock:
                self._update_position(order, fill)
                self._update_account(order, fill)
                entry["status"] = PaperOrderStatus.FILLED
                entry.setdefault("fills", []).append(fill)
                self._persist_order(order, fill)
            paper_metrics.record_fill()
            self._publish_event(
                "PaperOrderPartiallyFilled" if is_partial else "PaperOrderFilled",
                order, order_id, fill,
            )
            filled += 1
        return filled

    async def get_holdings(self) -> list:
        return []

    async def get_funds(self) -> Funds:
        return Funds(
            total_margin=self._account.total_margin,
            used_margin=self._account.used_margin,
            available_margin=self._account.available_margin,
            payin=self._account.payin,
            payout=self._account.payout,
            broker=PAPER_BROKER,
        )

    async def validate_order(self, order: NormalizedOrder) -> dict:
        errors = []
        if not order.symbol:
            errors.append({"field": "symbol", "message": "Symbol is required"})
        if order.quantity <= 0:
            errors.append({"field": "quantity", "message": "Quantity must be positive"})
        if order.order_type in (OrderType.LIMIT, OrderType.SL, OrderType.SLM) and order.price <= 0:
            errors.append({"field": "price", "message": "Price required for LIMIT/SL orders"})
        return {"valid": len(errors) == 0, "errors": errors}

    def update_config(self, config: PaperConfig) -> None:
        self._config = config
        self._fill_engine = FillEngine(config)
        self._reset_account()

    def get_config(self) -> PaperConfig:
        return self._config

    def get_metrics(self) -> dict:
        return paper_metrics.stats

    def _update_position(self, order: NormalizedOrder, fill: PaperFill) -> None:
        symbol = order.symbol
        pos = self._positions.get(symbol)
        if not pos:
            pos = PaperPosition(symbol=symbol, product=order.product.value if hasattr(order.product, "value") else "INTRADAY")
            self._positions[symbol] = pos

        side = order.side.value if hasattr(order.side, "value") else str(order.side)
        qty = fill.filled_quantity
        price = fill.filled_price

        if side == "BUY":
            new_buy_qty = pos.buy_quantity + qty
            pos.average_buy_price = ((pos.average_buy_price * pos.buy_quantity) + (price * qty)) / max(new_buy_qty, 1)
            pos.buy_quantity = new_buy_qty
            pos.quantity = pos.buy_quantity - pos.sell_quantity
        else:
            new_sell_qty = pos.sell_quantity + qty
            pos.average_sell_price = ((pos.average_sell_price * pos.sell_quantity) + (price * qty)) / max(new_sell_qty, 1)
            pos.sell_quantity = new_sell_qty
            pos.quantity = pos.buy_quantity - pos.sell_quantity

        if pos.quantity == 0:
            pos.realised_pnl += (pos.average_sell_price - pos.average_buy_price) * min(pos.buy_quantity, pos.sell_quantity)
            pos.buy_quantity = 0
            pos.sell_quantity = 0

        pos.last_price = price
        pos.unrealised_pnl = pos.quantity * (price - pos.average_buy_price) if pos.quantity > 0 else \
                             abs(pos.quantity) * (pos.average_sell_price - price) if pos.quantity < 0 else 0.0
        pos.m2m = pos.realised_pnl + pos.unrealised_pnl

        self._publish_event("PaperPositionUpdated", order, fill.order_id)

    def _update_account(self, order: NormalizedOrder, fill: PaperFill) -> None:
        """Recompute the account from the open positions after a fill.

        Margin used is the cost of what is still open (quantity times entry price), so closing
        a position releases it. This used to add every BUY fill's gross to ``used_margin`` and
        never take it back: two option round trips left 3.85 lakh "used" on a flat book, and a
        few more trades would have been rejected for margin. Realised P&L is added to what is
        available, so a profit can be traded and a loss reduces buying power.
        """
        used = 0.0
        for p in self._positions.values():
            if p.quantity > 0:
                used += p.quantity * p.average_buy_price
            elif p.quantity < 0:
                used += -p.quantity * p.average_sell_price
        realised = sum(p.realised_pnl for p in self._positions.values())
        self._account.used_margin = round(used, 2)
        self._account.available_margin = round(self._account.total_margin + realised - used, 2)
        self._account.m2m_unrealised = sum(p.unrealised_pnl for p in self._positions.values())
        self._account.current_value = round(
            self._account.total_margin + realised + self._account.m2m_unrealised, 2
        )

    def _opening_quantity(self, order: NormalizedOrder) -> int:
        """How much of ``order`` opens or adds to exposure, rather than closing a holding.

        A SELL against a long (or a BUY against a short) closes what is already held and needs
        no new margin. Charging margin for it is what rejected a stop-loss/target exit with
        "Insufficient margin" and left the position open with no protection.
        """
        pos = self._positions.get(order.symbol)
        held = int(pos.quantity) if pos else 0
        side = order.side.value if hasattr(order.side, "value") else str(order.side)
        qty = int(order.quantity)
        if side == "SELL" and held > 0:
            return max(qty - held, 0)
        if side == "BUY" and held < 0:
            return max(qty + held, 0)
        return qty

    async def _check_margin(self, order: NormalizedOrder) -> bool:
        price = order.price if order.price and order.price > 0 else order.trigger_price or 0
        if price <= 0:
            price = 100.0
        opening = self._opening_quantity(order)
        if opening <= 0:
            return True
        required = opening * price
        if required > self._account.available_margin:
            logger.warning("Insufficient paper margin: need %.2f, have %.2f", required, self._account.available_margin)
            return False
        return True

    def _to_position_model(self, pos: PaperPosition) -> Position:
        exch = Exchange.BSE if "SENSEX" in (pos.symbol or "").upper() else Exchange.NSE
        return Position(
            symbol=pos.symbol,
            exchange=exch,
            quantity=pos.quantity,
            buy_quantity=pos.buy_quantity,
            sell_quantity=pos.sell_quantity,
            average_buy_price=pos.average_buy_price,
            average_sell_price=pos.average_sell_price,
            unrealised_pnl=pos.unrealised_pnl,
            realised_pnl=pos.realised_pnl,
            m2m=pos.m2m,
            product=ProductType.INTRADAY,
            multiplier=pos.multiplier,
            broker=PAPER_BROKER,
            last_price=pos.last_price,
        )

    def _persist_order(self, order: NormalizedOrder, fill: PaperFill) -> None:
        """Write the paper broker's view of an order to the shared `orders` table.

        Why delete-then-insert rather than `upsert(..., on_conflict="user_id,client_order_id")`:

        That upsert could never work here. `orders` carries **partial** unique indexes —

            CREATE UNIQUE INDEX idx_orders_client_order_id ON orders (user_id, client_order_id)
                WHERE (client_order_id <> '')

        and Postgres will only infer a conflict target from a partial index if the statement
        reproduces the index predicate. supabase-py has no way to send one, so every call failed:

            Failed to persist paper order: 42P10 — there is no unique or exclusion constraint
            matching the ON CONFLICT specification

        The index has to stay partial: `NormalizedOrder.id` defaults to `""` and is stripped from
        the payload, so most rows carry an empty `client_order_id` and a non-partial unique index
        over it would reject the second such row outright. The primary key is not an option either,
        for the same reason — `id` is absent from the payload.

        So the row is replaced explicitly. This writes to the same row `execution/manager.py`
        inserts into, keyed the same way, and `core/telegram.py` already establishes delete+insert
        as the workaround for this exact PostgREST limitation.
        """
        try:
            supabase = get_supabase()
            data = order.model_dump(mode="json")
            for field in ("id", "run_id", "signal_id", "validity", "disclosed_quantity", "user_strategy_id"):
                if field in data and not data[field]:
                    del data[field]
            if data.get("user_strategy_id"):
                # orders.strategy_id references the catalog table; a builder strategy's id there
                # failed the insert, so the paper order was never stored.
                data.pop("strategy_id", None)

            client_order_id = data.get("client_order_id") or ""
            if client_order_id:
                (
                    supabase.table("orders")
                    .delete()
                    .eq("user_id", data.get("user_id", ""))
                    .eq("client_order_id", client_order_id)
                    .execute()
                )
            supabase.table("orders").insert(data).execute()
        except Exception as e:
            logger.error("Failed to persist paper order: %s", e)

    def _publish_event(self, event_type: str, order: NormalizedOrder, order_id: str, fill: PaperFill | None = None):
        try:
            payload = {
                "order_id": order_id,
                "symbol": order.symbol,
                "side": order.side.value if hasattr(order.side, "value") else "",
                "quantity": order.quantity,
                "price": order.price,
                "broker": PAPER_BROKER,
                "paper": True,
            }
            if fill:
                payload["fill"] = fill.model_dump()
            event = ExecutionEvent(
                event_type=event_type,
                execution_request_id=order_id,
                user_id=self.user_id,
                broker=PAPER_BROKER,
                symbol=order.symbol,
                side=order.side.value if hasattr(order.side, "value") else "",
                payload=payload,
            )
            fire_and_forget(execution_event_bus.publish(event))
        except Exception as e:
            logger.error("Failed to publish paper event: %s", e)
