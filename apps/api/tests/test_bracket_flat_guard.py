"""A paper bracket never fires once the paper book no longer holds its side.

Found Dec 16: a stale SELL bracket on SENSEX 84800 PE stayed armed after the position
was closed; when its level was hit it would have bought 400 and opened a new long.
"""
from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from oms.models import BracketOrder


@pytest.fixture
def mgr():
    from oms.manager import OrderManager

    m = OrderManager()
    with patch("oms.manager.save_bracket_order", new=AsyncMock()):
        yield m


def _bracket(side: str = "SELL", qty: int = 400, symbol: str = "BSE:SENSEX26D1784800PE") -> BracketOrder:
    return BracketOrder(
        oms_order_id="b1", parent_order_id="p1", user_id="u1", symbol=symbol, quantity=qty,
        entry_price=1180.03, stop_loss_price=1298.03, target_price=1003.03,
        entry_filled=True, active=True, side=side, broker="paper",
    )


def _pm(qty: int | None):
    pm = MagicMock()
    if qty is None:
        pm.get_position.return_value = None
    else:
        pm.get_position.return_value = MagicMock(quantity=qty, is_open=qty != 0)
    return pm


@pytest.mark.asyncio
@pytest.mark.parametrize("held", [None, 0, 400])
async def test_flat_or_wrong_side_disarms_without_an_order(mgr, held) -> None:
    b = _bracket("SELL")  # protects a short; a long or nothing means there is no short
    with patch("execution_engine.position_manager", _pm(held)), \
         patch.object(mgr, "place_order", new=AsyncMock()) as place:
        await mgr._place_exit(b, "SL", 1300.0)
    place.assert_not_awaited()
    assert not b.active


@pytest.mark.asyncio
async def test_exit_is_capped_to_what_is_held_and_uses_bse(mgr) -> None:
    from oms.models import OMSOrderState

    b = _bracket("BUY", qty=400)
    placed = MagicMock(state=OMSOrderState.FILLED, oms_order_id="x1", broker_order_id="", broker="paper")
    with patch("execution_engine.position_manager", _pm(200)), \
         patch.object(mgr, "place_order", new=AsyncMock(return_value=placed)) as place:
        await mgr._place_exit(b, "TARGET", 1100.0)
    req = place.await_args.args[0]
    assert req.quantity == 200 and req.side == "SELL" and req.exchange == "BSE"
    assert b.target_order_id == "x1" and not b.active


def test_squareoff_exits_get_no_bracket_of_their_own() -> None:
    from oms.manager import EXIT_SOURCES

    assert "squareoff" in EXIT_SOURCES
