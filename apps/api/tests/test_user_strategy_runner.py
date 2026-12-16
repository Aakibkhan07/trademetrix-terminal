"""Tests for user strategy server runner (time-based square-off)."""

import pytest
from datetime import datetime, timezone, timedelta
from unittest.mock import AsyncMock, patch

from engine.user_strategy_runner import (
    UserStrategyRunner, _mark_squared_off_today,
)


@pytest.mark.asyncio
async def test_square_off_triggers_at_exit_time():
    """Square-off fires when current time >= exit_time and day matches."""
    runner = UserStrategyRunner()

    mock_rows = [
        {
            "id": "strat-1",
            "user_id": "user-1",
            "exit_time": "10:00",
            "days_of_week": [1, 2, 3, 4, 5],
            "underlying_from": "cash",
            "strategy_type": "intraday",
            "name": "Test",
        },
    ]

    with patch("engine.user_strategy_runner.async_safe_execute", AsyncMock(return_value=mock_rows)), \
         patch("engine.user_strategy_runner._mark_squared_off_today", AsyncMock(return_value=True)), \
         patch("engine.user_strategy_runner._get_open_legs", AsyncMock(return_value=[
             {"leg_order": 1, "symbol": "NIFTY...CE", "side": "buy", "quantity": 65},
         ])), \
         patch("engine.user_strategy_runner.handle_square_off", AsyncMock(return_value=[
             {"leg_order": 1, "result": {"success": True, "reason": ""}},
         ])) as mock_sqoff:

        ist_now = datetime(2026, 7, 6, 10, 30, tzinfo=timezone(timedelta(hours=5, minutes=30)))
        await runner._check_square_off(ist_now)

        assert mock_sqoff.called


@pytest.mark.asyncio
async def test_square_off_skips_before_exit():
    """Square-off does NOT fire before exit_time."""
    runner = UserStrategyRunner()

    mock_rows = [
        {
            "id": "strat-1",
            "user_id": "user-1",
            "exit_time": "15:00",
            "days_of_week": [1, 2, 3, 4, 5],
            "underlying_from": "cash",
            "strategy_type": "intraday",
            "name": "Test",
        },
    ]

    with patch("engine.user_strategy_runner.async_safe_execute", AsyncMock(return_value=mock_rows)), \
         patch("engine.user_strategy_runner.handle_square_off", AsyncMock()) as mock_sqoff:

        ist_now = datetime(2026, 7, 6, 10, 30, tzinfo=timezone(timedelta(hours=5, minutes=30)))
        await runner._check_square_off(ist_now)

        assert not mock_sqoff.called


@pytest.mark.asyncio
async def test_square_off_skips_weekend():
    """Square-off does NOT fire on days outside days_of_week."""
    runner = UserStrategyRunner()

    mock_rows = [
        {
            "id": "strat-1",
            "user_id": "user-1",
            "exit_time": "10:00",
            "days_of_week": [1, 2, 3, 4, 5],  # Mon-Fri
            "underlying_from": "cash",
            "strategy_type": "intraday",
            "name": "Test",
        },
    ]

    with patch("engine.user_strategy_runner.async_safe_execute", AsyncMock(return_value=mock_rows)), \
         patch("engine.user_strategy_runner.handle_square_off", AsyncMock()) as mock_sqoff:

        # Sunday (day 7 in isoweekday)
        ist_now = datetime(2026, 7, 5, 15, 30, tzinfo=timezone(timedelta(hours=5, minutes=30)))
        await runner._check_square_off(ist_now)

        assert not mock_sqoff.called


@pytest.mark.asyncio
async def test_square_off_skips_already_done():
    """Square-off skips if already squared off today."""
    runner = UserStrategyRunner()

    mock_rows = [
        {
            "id": "strat-1",
            "user_id": "user-1",
            "exit_time": "10:00",
            "days_of_week": [1, 2, 3, 4, 5],
            "underlying_from": "cash",
            "strategy_type": "intraday",
            "name": "Test",
        },
    ]

    with patch("engine.user_strategy_runner.async_safe_execute", AsyncMock(return_value=mock_rows)), \
         patch("engine.user_strategy_runner._mark_squared_off_today", AsyncMock(return_value=False)), \
         patch("engine.user_strategy_runner.handle_square_off", AsyncMock()) as mock_sqoff:

        ist_now = datetime(2026, 7, 6, 15, 30, tzinfo=timezone(timedelta(hours=5, minutes=30)))
        await runner._check_square_off(ist_now)

        assert not mock_sqoff.called


@pytest.mark.asyncio
async def test_square_off_no_active_strategies():
    """No active strategies → no-op."""
    runner = UserStrategyRunner()

    with patch("engine.user_strategy_runner.async_safe_execute", AsyncMock(return_value=[])), \
         patch("engine.user_strategy_runner.handle_square_off", AsyncMock()) as mock_sqoff:

        ist_now = datetime(2026, 7, 6, 15, 30, tzinfo=timezone(timedelta(hours=5, minutes=30)))
        await runner._check_square_off(ist_now)

        assert not mock_sqoff.called


@pytest.mark.asyncio
async def test_mark_squared_off_cache():
    """Marking square-off persists to Redis with TTL."""
    with patch("engine.user_strategy_runner.cache.set_nx", AsyncMock()) as mock_set:
        await _mark_squared_off_today("user-1", "strat-1")
        assert mock_set.called
        args, kwargs = mock_set.call_args
        assert kwargs.get("ttl") == 86400


@pytest.mark.asyncio
async def test_runner_start_stop():
    """Runner start/stop lifecycle works."""
    runner = UserStrategyRunner()
    assert runner._running is False

    with patch("engine.user_strategy_runner.asyncio.create_task") as mock_task:
        await runner.start()
        assert runner._running is True
        assert mock_task.called

    assert runner._running is True
    await runner.stop()
    assert runner._running is False


@pytest.mark.asyncio
async def test_activate_deactivate_strategy():
    """Activate/deactivate transitions work."""
    runner = UserStrategyRunner()

    with patch("engine.user_strategy_runner.async_safe_single", AsyncMock(return_value={"user_id": "user-1"})), \
         patch("engine.user_strategy_runner.cancel_pending_reentries", AsyncMock()) as mock_cancel:

        await runner.activate_strategy("strat-1")
        await runner.deactivate_strategy("strat-1", reason="test")
        assert mock_cancel.called


# ── Square-off closes what the strategy actually holds (Dec 2026) ──

def test_open_legs_are_the_net_filled_quantity_per_symbol():
    from engine.user_strategy_runner import _net_open_legs
    rows = [
        {"symbol": "BSE:SENSEX26D1785000CE", "side": "SELL", "quantity": 20, "filled_quantity": 20, "status": "FILLED", "is_paper": True},
        {"symbol": "BSE:SENSEX26D1785000PE", "side": "SELL", "quantity": 20, "filled_quantity": 20, "status": "FILLED", "is_paper": True},
        {"symbol": "BSE:SENSEX26D1785000PE", "side": "BUY", "quantity": 20, "filled_quantity": 20, "status": "FILLED", "is_paper": True},
        {"symbol": "BSE:SENSEX26D1785100CE", "side": "BUY", "quantity": 20, "filled_quantity": 0, "status": "REJECTED", "is_paper": True},
    ]
    legs = _net_open_legs(rows)
    assert legs == [{
        "leg_order": 1, "symbol": "BSE:SENSEX26D1785000CE", "side": "sell",
        "quantity": 20, "is_paper": True,
    }]


def test_open_legs_never_invent_a_strike():
    from engine.user_strategy_runner import _net_open_legs
    assert _net_open_legs([]) == []
    legs = _net_open_legs([
        {"symbol": "NSE:NIFTY26D2226000CE", "side": "BUY", "quantity": 65, "status": "FILLED", "is_paper": True},
    ])
    assert legs[0]["symbol"] == "NSE:NIFTY26D2226000CE"
    assert legs[0]["quantity"] == 65
    assert "24000" not in legs[0]["symbol"]


def test_paper_square_off_order_stays_on_paper_and_on_its_exchange():
    from risk.leg_controls import build_square_off_order
    order = build_square_off_order("s", "u", "BSE:SENSEX26D1785000CE", "sell", 20, 1,
                                   reason="time_square_off", is_paper=True)
    assert order.is_paper is True
    assert order.side.value == "BUY"
    assert order.exchange == "BSE"


@pytest.mark.asyncio
async def test_square_off_passes_paper_mode_through_to_the_order():
    from risk import leg_controls
    sent = []

    async def fake_exec(user_id, strategy_id, order, source):
        sent.append(order)
        return {"success": True, "reason": ""}

    with patch.object(leg_controls, "_is_squared_off", AsyncMock(return_value=False)), \
            patch.object(leg_controls, "_mark_squared_off", AsyncMock()), \
            patch.object(leg_controls, "_record_audit", AsyncMock()), \
            patch.object(leg_controls, "execute_leg_control", fake_exec):
        await leg_controls.handle_square_off("u", "s", [{
            "leg_order": 1, "symbol": "NSE:NIFTY26D2226000CE", "side": "buy",
            "quantity": 65, "is_paper": True,
        }], "15:15")
    assert len(sent) == 1 and sent[0].is_paper is True and sent[0].exchange == "NFO"


@pytest.mark.asyncio
async def test_paper_broker_marks_its_orders_as_paper_for_the_account():
    from core.models import NormalizedOrder, OrderSide, OrderType, ProductType
    from paper.paper_broker import PaperBroker
    b = PaperBroker("user-9")
    order = NormalizedOrder(symbol="NSE:RELIANCE-EQ", exchange="NSE", side=OrderSide.BUY,
                            order_type=OrderType.MARKET, product=ProductType.INTRADAY, quantity=1)
    with patch.object(b, "_check_margin", AsyncMock(return_value=False)):
        await b.place_order(order)
    assert order.is_paper is True
    assert order.user_id == "user-9"



def test_paper_and_live_fills_are_never_netted_together():
    from engine.user_strategy_runner import _net_open_legs
    rows = [
        {"symbol": "NSE:NIFTY26D2226000CE", "side": "BUY", "quantity": 65, "status": "FILLED", "is_paper": True},
        {"symbol": "NSE:NIFTY26D2226000CE", "side": "SELL", "quantity": 65, "status": "FILLED", "is_paper": False},
    ]
    legs = _net_open_legs(rows)
    assert [(l["side"], l["is_paper"]) for l in legs] == [("buy", True), ("sell", False)]


@pytest.mark.asyncio
async def test_open_legs_are_read_by_the_user_strategy_key():
    from engine import user_strategy_runner as r
    calls = []

    class Q:
        def table(self, name):
            calls.append(("table", name))
            return self
        def select(self, *a):
            return self
        def eq(self, col, val):
            calls.append((col, val))
            return self

    with patch.object(r, "get_supabase", lambda: Q()), \
            patch.object(r, "async_safe_execute", AsyncMock(return_value=[])):
        await r._get_open_legs("us-1", "u-1")
    assert ("user_strategy_id", "us-1") in calls
    assert ("strategy_id", "us-1") not in calls


@pytest.mark.asyncio
async def test_paper_order_of_a_user_strategy_is_stored_without_the_catalog_key():
    from core.models import NormalizedOrder, OrderSide, OrderType, ProductType
    from paper import paper_broker as pb
    inserted = []

    class T:
        def table(self, name): return self
        def delete(self): return self
        def eq(self, *a): return self
        def insert(self, data):
            inserted.append(data)
            return self
        def execute(self): return None

    b = pb.PaperBroker("user-9")
    order = NormalizedOrder(symbol="NSE:NIFTY26D2226000CE", exchange="NFO", side=OrderSide.BUY,
                            order_type=OrderType.MARKET, product=ProductType.INTRADAY, quantity=65,
                            strategy_id="us-1", user_strategy_id="us-1", user_id="user-9", is_paper=True)
    with patch.object(pb, "get_supabase", lambda: T()):
        b._persist_order(order, None)
    assert len(inserted) == 1
    assert "strategy_id" not in inserted[0]
    assert inserted[0]["user_strategy_id"] == "us-1"
