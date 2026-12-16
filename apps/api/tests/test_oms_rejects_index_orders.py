"""Orders on an index symbol are refused at once instead of sitting PENDING."""
from unittest.mock import AsyncMock, patch

import pytest

from execution.models import ExecutionRequest
from oms.models import OMSOrderState


@pytest.mark.asyncio
async def test_index_order_is_rejected_and_never_queued() -> None:
    from oms.manager import OrderManager

    m = OrderManager()
    req = ExecutionRequest(user_id="u1", broker="paper", symbol="NSE:NIFTY50-INDEX", exchange="NSE",
                           side="BUY", order_type="MARKET", product="INTRADAY", quantity=1, source="manual")
    with patch("oms.manager.save_order", new=AsyncMock()), \
         patch("oms.manager.remove_order", new=AsyncMock()), \
         patch("oms.manager.order_queue.enqueue", new=AsyncMock()) as enq:
        order = await m.place_order(req)
    assert order.state == OMSOrderState.REJECTED
    assert order.error_code == "INVALID_SYMBOL"
    enq.assert_not_awaited()


@pytest.mark.asyncio
async def test_option_order_still_queues() -> None:
    from oms.manager import OrderManager

    m = OrderManager()
    req = ExecutionRequest(user_id="u1", broker="paper", symbol="NSE:NIFTY26D2226000CE", exchange="NSE",
                           side="BUY", order_type="MARKET", product="INTRADAY", quantity=65, source="manual")
    with patch("oms.manager.save_order", new=AsyncMock()), \
         patch("oms.manager.order_queue.enqueue", new=AsyncMock()) as enq:
        order = await m.place_order(req)
    assert order.state == OMSOrderState.QUEUED
    enq.assert_awaited_once()
