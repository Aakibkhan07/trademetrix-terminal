"""Closing a paper position releases its margin; realised P&L changes buying power."""
from core.models import Exchange, NormalizedOrder, OrderSide, OrderType, ProductType
from paper.models import PaperFill
from paper.paper_broker import PAPER_BROKER, PaperBroker

SYM = "BSE:SENSEX26D1784800PE"


def _apply(broker: PaperBroker, side: str, qty: int, price: float) -> None:
    order = NormalizedOrder(
        symbol=SYM, exchange=Exchange("BSE"), side=OrderSide(side), order_type=OrderType("MARKET"),
        product=ProductType("INTRADAY"), quantity=qty, price=price, broker=PAPER_BROKER, user_id="u1",
    )
    fill = PaperFill(filled_quantity=qty, filled_price=price, order_id=f"{side}-{price}")
    broker._update_position(order, fill)  # noqa: SLF001
    broker._update_account(order, fill)  # noqa: SLF001


def test_open_position_uses_its_cost_and_closing_releases_it():
    b = PaperBroker("u1")
    b._reset_account()  # noqa: SLF001
    capital = b._account.total_margin  # noqa: SLF001

    _apply(b, "BUY", 400, 891.19)
    assert b._account.used_margin == round(400 * 891.19, 2)  # noqa: SLF001
    assert b._account.available_margin == round(capital - 400 * 891.19, 2)  # noqa: SLF001

    _apply(b, "SELL", 400, 1180.03)
    profit = round(400 * (1180.03 - 891.19), 2)
    assert b._account.used_margin == 0  # noqa: SLF001
    assert b._account.available_margin == round(capital + profit, 2)  # noqa: SLF001
    assert b._account.current_value == round(capital + profit, 2)  # noqa: SLF001


def test_a_short_uses_its_premium_and_a_loss_reduces_buying_power():
    b = PaperBroker("u1")
    b._reset_account()  # noqa: SLF001
    capital = b._account.total_margin  # noqa: SLF001

    _apply(b, "SELL", 400, 63.49)
    assert b._account.used_margin == round(400 * 63.49, 2)  # noqa: SLF001

    _apply(b, "BUY", 400, 72.41)
    assert b._account.used_margin == 0  # noqa: SLF001
    assert b._account.available_margin == round(capital - 400 * (72.41 - 63.49), 2)  # noqa: SLF001
