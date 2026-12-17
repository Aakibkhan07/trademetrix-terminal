"""Two paper-trading bugs found on a real SENSEX 84800 PE buy of 400 (Dec 16).

1. The Paper Trading page showed the position as **800**. The fill is reported twice (by the paper
   broker and by the execution manager). The trade ledger already refused the repeat, but the trade
   manager still announced it, and the position manager builds positions from those announcements.

2. A manual exit left the entry's automatic stop-loss/target armed. When the stop was later hit
   it sold the quantity again and the account went short; the exit also got a bracket of its own.
"""
from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from execution_engine.trades import _FILL_EVENTS, TradeLedger, TradeRecord


# ── 1. one fill, one position ─────────────────────────────────────────────────

def _trade(**over) -> TradeRecord:
    base = dict(user_id="u1", broker="paper", symbol="BSE:SENSEX26D1784800PE", side="BUY",
                quantity=400, price=891.19, is_paper=True, broker_order_id="paper_1_1")
    base.update(over)
    return TradeRecord(**base)


def test_ledger_add_reports_whether_it_recorded():
    ledger = TradeLedger()
    assert ledger.add(_trade(client_order_id="paper_1_1")) is True
    assert ledger.add(_trade(client_order_id="engine_id")) is False


@pytest.mark.asyncio
async def test_a_repeated_fill_is_announced_once():
    from execution_engine.trades import TradeManager

    published = []

    class _Bus:
        def publish(self, event):
            published.append(event)

        def subscribe(self, *a, **k):
            pass

    mgr = TradeManager(bus=_Bus(), ledger=TradeLedger(), store=None)
    trade_a = _trade(client_order_id="paper_1_1")
    trade_b = _trade(client_order_id="engine_id")
    builds = iter([trade_a, trade_b])

    class _Ev:
        type = next(iter(_FILL_EVENTS))

    with patch.object(TradeManager, "_build_trade", lambda self, ev: next(builds)):
        await mgr._on_order_event(_Ev())
        await mgr._on_order_event(_Ev())

    assert len(published) == 1, f"one fill was announced {len(published)} times"


# ── 2. a manual exit disarms the entry's bracket ─────────────────────────────

@pytest.fixture
def mgr():
    from oms.manager import OrderManager

    m = OrderManager()
    saved = dict(m._bracket_orders)
    m._bracket_orders.clear()
    with patch("oms.manager.save_bracket_order", new=AsyncMock()):
        yield m
    m._bracket_orders.clear()
    m._bracket_orders.update(saved)


def _order(oid: str, side: str, qty: int, price: float = 891.19):
    from oms.models import OmniOrder

    return OmniOrder(oms_order_id=oid, user_id="u1", broker="paper",
                     symbol="BSE:SENSEX26D1784800PE", side=side, quantity=qty,
                     filled_quantity=qty, average_price=price, source="manual")


def _active(m):
    return [b for b in m._bracket_orders.values() if b.active]


@pytest.mark.asyncio
async def test_entry_gets_a_bracket(mgr):
    await mgr._attach_auto_bracket(_order("buy1", "BUY", 400))
    [b] = _active(mgr)
    assert (b.side, b.quantity) == ("BUY", 400)


@pytest.mark.asyncio
async def test_full_manual_exit_disarms_the_bracket_and_gets_none(mgr):
    await mgr._attach_auto_bracket(_order("buy1", "BUY", 400))
    await mgr._attach_auto_bracket(_order("sell1", "SELL", 400, price=930.0))
    assert _active(mgr) == [], "the old stop would sell 400 again and leave the account short"


@pytest.mark.asyncio
async def test_partial_exit_shrinks_the_bracket_to_what_is_still_held(mgr):
    await mgr._attach_auto_bracket(_order("buy1", "BUY", 400))
    await mgr._attach_auto_bracket(_order("sell1", "SELL", 100, price=930.0))
    [b] = _active(mgr)
    assert (b.side, b.quantity) == ("BUY", 300)


@pytest.mark.asyncio
async def test_a_flip_protects_only_the_new_side(mgr):
    await mgr._attach_auto_bracket(_order("buy1", "BUY", 400))
    await mgr._attach_auto_bracket(_order("sell1", "SELL", 600, price=930.0))
    [b] = _active(mgr)
    assert (b.side, b.quantity) == ("SELL", 200)


@pytest.mark.asyncio
async def test_other_symbols_and_users_are_untouched(mgr):
    from oms.models import OmniOrder

    await mgr._attach_auto_bracket(_order("buy1", "BUY", 400))
    other = OmniOrder(oms_order_id="sell2", user_id="u2", broker="paper",
                      symbol="BSE:SENSEX26D1784800PE", side="SELL", quantity=400,
                      filled_quantity=400, average_price=930.0, source="manual")
    await mgr._attach_auto_bracket(other)
    sides = sorted((b.user_id, b.side, b.quantity) for b in _active(mgr))
    assert sides == [("u1", "BUY", 400), ("u2", "SELL", 400)]


# ── 3. closing a position needs no margin ─────────────────────────────────────

def _paper_order(side: str, qty: int):
    from core.models import Exchange, NormalizedOrder, OrderSide, OrderType, ProductType

    return NormalizedOrder(symbol="BSE:SENSEX26D1784800PE", exchange=Exchange.BSE,
                           side=OrderSide(side), order_type=OrderType.LIMIT,
                           product=ProductType.INTRADAY, quantity=qty, price=1024.87,
                           broker="paper", user_id="u1", is_paper=True)


def _broker_holding(qty: int):
    from paper.paper_broker import PaperBroker
    from paper.models import PaperPosition

    b = PaperBroker(user_id="u1")
    b._account.available_margin = 114_560.0
    if qty:
        b._positions["BSE:SENSEX26D1784800PE"] = PaperPosition(
            symbol="BSE:SENSEX26D1784800PE", quantity=qty,
            buy_quantity=max(qty, 0), sell_quantity=max(-qty, 0))
    return b


@pytest.mark.asyncio
async def test_selling_a_long_needs_no_margin():
    """The real case: target exit of 400 needed 409,948 against 114,560 available."""
    assert await _broker_holding(400)._check_margin(_paper_order("SELL", 400)) is True


@pytest.mark.asyncio
async def test_a_fresh_short_still_needs_margin():
    assert await _broker_holding(0)._check_margin(_paper_order("SELL", 400)) is False


@pytest.mark.asyncio
async def test_only_the_part_past_the_holding_is_charged():
    b = _broker_holding(400)
    assert b._opening_quantity(_paper_order("SELL", 500)) == 100
    assert b._opening_quantity(_paper_order("BUY", 100)) == 100


# ── 4. a rejected exit puts the bracket back on watch ─────────────────────────

@pytest.mark.asyncio
async def test_rejected_exit_rearms_the_bracket(mgr):
    from oms.models import OMSOrderState, OmniOrder

    mgr._exit_failures.clear()
    await mgr._attach_auto_bracket(_order("buy1", "BUY", 400))
    [b] = _active(mgr)
    b.target_order_id, b.active = "exit1", False

    rejected = OmniOrder(oms_order_id="exit1", user_id="u1", broker="paper",
                         symbol=b.symbol, side="SELL", quantity=400, source="exit_target",
                         state=OMSOrderState.REJECTED, message="Insufficient margin")
    await mgr._rearm_bracket_after_failed_exit(rejected)

    assert b.active and not b.target_order_id and b.quantity == 400


@pytest.mark.asyncio
async def test_a_bracket_is_not_rearmed_forever(mgr):
    from oms.manager import MAX_EXIT_RETRIES
    from oms.models import OMSOrderState, OmniOrder

    mgr._exit_failures.clear()
    await mgr._attach_auto_bracket(_order("buy1", "BUY", 400))
    [b] = _active(mgr)
    for i in range(MAX_EXIT_RETRIES + 1):
        b.target_order_id, b.active = f"exit{i}", False
        await mgr._rearm_bracket_after_failed_exit(OmniOrder(
            oms_order_id=f"exit{i}", user_id="u1", broker="paper", symbol=b.symbol,
            side="SELL", quantity=400, source="exit_target", state=OMSOrderState.REJECTED))
    assert not b.active, "a permanently failing exit must not place an order every 2 seconds"


# ── 5. a doubled position restored from the checkpoint is corrected ──────────

def _fill(boid: str, side: str = "BUY", qty: int = 400, price: float = 891.19, **over):
    row = dict(user_id="u1", symbol="BSE:SENSEX26D1784800PE", side=side, quantity=qty,
               filled_quantity=qty, average_price=price, broker_order_id=boid)
    row.update(over)
    return row


def test_replay_counts_a_repeated_fill_row_once():
    from execution_engine.persistence import _rebuild_paper_fifos

    fifos = _rebuild_paper_fifos([_fill("paper_1"), _fill("paper_1")])
    assert fifos["u1:paper:BSE:SENSEX26D1784800PE"].net_quantity == 400


@pytest.mark.asyncio
async def test_doubled_restore_is_corrected_and_others_are_left_alone():
    from execution_engine import position_manager
    from execution_engine.fifo import FifoLots
    from execution_engine.persistence import reconcile_paper_positions
    from execution_engine.positions import EnginePosition

    doubled = "u1:paper:BSE:SENSEX26D1784800PE"
    other = "u1:paper:NSE:NIFTY26D1624000CE"
    saved = (dict(position_manager._fifos), dict(position_manager._positions))
    try:
        position_manager._fifos[doubled] = FifoLots.from_lots({"longs": [[400, 891.19], [400, 891.19]], "shorts": []})
        position_manager._positions[doubled] = EnginePosition(user_id="u1", broker="paper",
            symbol="BSE:SENSEX26D1784800PE", quantity=800, open_quantity=800, last_price=930.0)
        # Engine holds 300, record says 100: not the doubling signature, so not touched.
        position_manager._fifos[other] = FifoLots.from_lots({"longs": [[300, 100.0]], "shorts": []})

        rows = [_fill("paper_1"), _fill("p2", symbol="NSE:NIFTY26D1624000CE", qty=100, price=100.0)]
        q = AsyncMock(return_value=rows)
        with patch("core.safe_query.async_safe_execute", q), patch("core.db.get_supabase"):
            corrected = await reconcile_paper_positions()

        assert corrected == 1
        assert position_manager._fifos[doubled].net_quantity == 400
        assert position_manager._positions[doubled].quantity == 400
        assert position_manager._fifos[other].net_quantity == 300
    finally:
        position_manager._fifos.clear()
        position_manager._fifos.update(saved[0])
        position_manager._positions.clear()
        position_manager._positions.update(saved[1])


@pytest.mark.asyncio
async def test_doubled_realised_pnl_of_a_closed_position_is_corrected():
    from execution_engine import pnl_engine, position_manager
    from execution_engine.fifo import FifoLots
    from execution_engine.persistence import reconcile_paper_positions
    from execution_engine.positions import EnginePosition

    ce = "u1:paper:BSE:SENSEX26D1784800CE"
    pe = "u1:paper:BSE:SENSEX26D1784800PE"
    saved = (dict(position_manager._fifos), dict(position_manager._positions))
    try:
        for key, sym, pnl in ((ce, "BSE:SENSEX26D1784800CE", -7136.0), (pe, "BSE:SENSEX26D1784800PE", 115536.0)):
            position_manager._fifos[key] = FifoLots()
            position_manager._positions[key] = EnginePosition(
                user_id="u1", broker="paper", symbol=sym, realised_pnl=pnl)

        rows = [
            _fill("c1", side="SELL", price=63.49, symbol="BSE:SENSEX26D1784800CE"),
            _fill("c2", side="BUY", price=72.41, symbol="BSE:SENSEX26D1784800CE"),
            _fill("p1", side="BUY", price=891.19),
            _fill("p2", side="SELL", price=1180.03),
        ]
        q = AsyncMock(return_value=rows)
        recompute = MagicMock()
        with patch("core.safe_query.async_safe_execute", q), patch("core.db.get_supabase"), \
                patch.object(pnl_engine, "recompute", recompute):
            corrected = await reconcile_paper_positions()

        assert corrected == 1
        assert position_manager._positions[ce].realised_pnl == -3568.0
        assert position_manager._positions[pe].realised_pnl == 115536.0
        recompute.assert_called_once_with("u1", "paper")
    finally:
        position_manager._fifos.clear()
        position_manager._fifos.update(saved[0])
        position_manager._positions.clear()
        position_manager._positions.update(saved[1])


def test_order_total_value_is_derived_from_the_fill():
    from core.models import Exchange, NormalizedOrder, OrderSide, OrderType, ProductType

    o = NormalizedOrder(
        symbol="BSE:SENSEX26D1784800PE", exchange=Exchange.BSE, side=OrderSide.SELL,
        order_type=OrderType.MARKET, product=ProductType.INTRADAY, quantity=400,
    )
    assert o.model_dump(mode="json")["total_value"] == 0
    o.filled_quantity = 400
    o.average_price = 1180.03
    assert o.model_dump(mode="json")["total_value"] == 472012.0
    o.total_value = 5.0
    assert o.model_dump(mode="json")["total_value"] == 5.0


def test_auto_bracket_target_is_one_to_two():
    from oms import manager as m

    assert m.SL_PCT_DEFAULT * m.RR_TARGET_DEFAULT == pytest.approx(0.20)


@pytest.mark.asyncio
async def test_strategy_entry_gets_no_second_bracket(mgr):
    """A managed strategy runs its own stop, target and trailing stop."""
    order = _order("strat1", "BUY", 400)
    order.source = "strategy"
    await mgr._attach_auto_bracket(order)
    assert _active(mgr) == []
