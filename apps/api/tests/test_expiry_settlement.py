from datetime import date, datetime
from unittest.mock import AsyncMock, patch

import pytest

from application.services import expiry_settlement as es
from core.models import OrderResult


def test_intrinsic_value():
    assert es.intrinsic_value("CE", 83600, 83900.5) == 300.5
    assert es.intrinsic_value("CE", 83600, 83400) == 0.0
    assert es.intrinsic_value("PE", 83600, 83400) == 200.0
    assert es.intrinsic_value("PE", 83600, 0) == 0.0


def test_is_due():
    exp = date(2026, 12, 17)
    assert not es.is_due(exp, datetime(2026, 12, 17, 15, 20, tzinfo=es.IST))
    assert es.is_due(exp, datetime(2026, 12, 17, 15, 31, tzinfo=es.IST))
    assert es.is_due(exp, datetime(2026, 12, 18, 9, 0, tzinfo=es.IST))
    assert not es.is_due(exp, datetime(2026, 12, 16, 16, 0, tzinfo=es.IST))


@pytest.mark.asyncio
async def test_open_positions_nets_buys_and_sells():
    rows = [
        {"user_id": "u1", "symbol": "BSE:SENSEX26D1783600CE", "side": "BUY", "quantity": 1000, "filled_quantity": 1000},
        {"user_id": "u1", "symbol": "BSE:SENSEX26D1783600CE", "side": "BUY", "quantity": 1000, "filled_quantity": 1000},
        {"user_id": "u1", "symbol": "BSE:SENSEX26D1783600CE", "side": "SELL", "quantity": 1000, "filled_quantity": 1000},
        {"user_id": "u1", "symbol": "BSE:SENSEX26D1783300CE", "side": "BUY", "quantity": 1000, "filled_quantity": 1000},
        {"user_id": "u1", "symbol": "BSE:SENSEX26D1783300CE", "side": "SELL", "quantity": 1000, "filled_quantity": 1000},
        {"user_id": "u1", "symbol": "NSE:RELIANCE-EQ", "side": "BUY", "quantity": 5, "filled_quantity": 5},
    ]
    with patch.object(es, "async_safe_execute", AsyncMock(return_value=rows)), \
         patch.object(es, "get_supabase"):
        out = await es.open_paper_option_positions()
    assert out == [{"user_id": "u1", "symbol": "BSE:SENSEX26D1783600CE", "quantity": 1000}]


@pytest.mark.asyncio
async def test_settles_expired_call_at_intrinsic_and_skips_live_contracts():
    positions = [
        {"user_id": "u1", "symbol": "BSE:SENSEX26D1783600CE", "quantity": 1000},
        {"user_id": "u1", "symbol": "BSE:SENSEX26D2483600CE", "quantity": 20},
    ]
    sent = []

    async def fake_execute(user_id, order, source):
        sent.append(order)
        return OrderResult(success=True, message="ok", status="filled")

    now = datetime(2026, 12, 17, 15, 40, tzinfo=es.IST)
    with patch.object(es, "open_paper_option_positions", AsyncMock(return_value=positions)), \
         patch.object(es, "_spot_price", AsyncMock(return_value=83750.0)), \
         patch("engine.gate.execute_order", side_effect=fake_execute):
        settled = await es.settle_expired_positions(now)

    assert len(sent) == 1
    order = sent[0]
    assert order.symbol == "BSE:SENSEX26D1783600CE"
    assert order.side.value == "SELL" and order.quantity == 1000
    assert order.price == 150.0
    assert order.source == "expiry_settlement" and order.is_paper
    assert settled[0]["price"] == 150.0


@pytest.mark.asyncio
async def test_worthless_option_settles_at_one_tick():
    positions = [{"user_id": "u1", "symbol": "BSE:SENSEX26D1783600CE", "quantity": 1000}]
    sent = []

    async def fake_execute(user_id, order, source):
        sent.append(order)
        return OrderResult(success=True, message="ok", status="filled")

    now = datetime(2026, 12, 17, 15, 40, tzinfo=es.IST)
    with patch.object(es, "open_paper_option_positions", AsyncMock(return_value=positions)), \
         patch.object(es, "_spot_price", AsyncMock(return_value=83000.0)), \
         patch("engine.gate.execute_order", side_effect=fake_execute):
        await es.settle_expired_positions(now)
    assert sent[0].price == es.MIN_SETTLE_PRICE


@pytest.mark.asyncio
async def test_no_index_price_skips():
    positions = [{"user_id": "u1", "symbol": "BSE:SENSEX26D1783600CE", "quantity": 1000}]
    execute = AsyncMock()
    now = datetime(2026, 12, 17, 15, 40, tzinfo=es.IST)
    with patch.object(es, "open_paper_option_positions", AsyncMock(return_value=positions)), \
         patch.object(es, "_spot_price", AsyncMock(return_value=0.0)), \
         patch("engine.gate.execute_order", execute):
        assert await es.settle_expired_positions(now) == []
    execute.assert_not_called()


@pytest.mark.asyncio
async def test_settlement_order_names_the_option_contract():
    positions = [{"user_id": "u1", "symbol": "BSE:SENSEX26D1783600CE", "quantity": 1000}]
    sent = []

    async def fake_execute(user_id, order, source):
        sent.append(order)
        return OrderResult(success=True, message="ok", status="filled")

    now = datetime(2026, 12, 17, 15, 40, tzinfo=es.IST)
    with patch.object(es, "open_paper_option_positions", AsyncMock(return_value=positions)), \
         patch.object(es, "_spot_price", AsyncMock(return_value=83000.0)), \
         patch("engine.gate.execute_order", side_effect=fake_execute):
        await es.settle_expired_positions(now)
    order = sent[0]
    assert order.instrument_type.value == "OPT"
    assert order.option_type.value == "CE"
    assert order.strike_price == 83600.0
    assert order.expiry_date == "2026-12-17"


@pytest.mark.asyncio
async def test_paper_fill_uses_settlement_price_not_last_trade():
    """Dec 17: the last trade was 0.50 while the settlement price was 0.05."""
    from core.models import Exchange, NormalizedOrder, OrderSide, OrderType, ProductType
    from paper.fill_engine import FillEngine
    from paper.models import PaperConfig

    order = NormalizedOrder(
        symbol="BSE:SENSEX26D1783600CE", exchange=Exchange.BSE, product=ProductType.INTRADAY,
        side=OrderSide.SELL, order_type=OrderType.MARKET,
        quantity=1000, price=0.05, is_paper=True, source="expiry_settlement",
    )
    with patch("paper.fill_engine.market_cache.get_quote", return_value={"last_price": 0.5}):
        fill = await FillEngine(PaperConfig()).simulate_fill(order, "u1")
    assert fill.filled_price == 0.05
    assert fill.filled_quantity == 1000
