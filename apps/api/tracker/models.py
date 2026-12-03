"""Normalised trade-book rows for the read-only Trade Tracker.

Every broker reader turns its own trade-book payload into ``TradeRow``. Nothing in this
package places, modifies or cancels an order: it only reads what already happened in a
client's demat account.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))

#: Brokers whose trade book the tracker can read today. Each needs a reader in ``readers``.
SUPPORTED_BROKERS: tuple[str, ...] = ("fyers", "dhan")


@dataclass(frozen=True)
class TradeRow:
    """One executed fill, as the broker reported it."""

    broker: str
    broker_trade_key: str  # stable per broker; the dedupe key
    order_id: str
    symbol: str  # broker's own symbol, e.g. "NSE:SBIN-EQ" or "NIFTY-Dec2026-25700-CE"
    display_symbol: str  # what the client panel shows
    exchange: str  # NSE / BSE / MCX
    segment: str  # EQ / FO / CD / COM
    product: str  # MIS / NRML / CNC / MTF / CO / BO
    side: str  # BUY / SELL
    quantity: int
    price: float
    traded_at: datetime  # timezone-aware
    exchange_order_id: str = ""
    trade_number: str = ""
    raw: dict = field(default_factory=dict, compare=False, hash=False)

    @property
    def session_date(self) -> date:
        return self.traded_at.astimezone(IST).date()

    @property
    def value(self) -> float:
        return round(self.quantity * self.price, 2)

    def to_db(self, user_id: str) -> dict:
        d = asdict(self)
        d.pop("raw")
        d.update(
            user_id=user_id,
            traded_at=self.traded_at.isoformat(),
            session_date=self.session_date.isoformat(),
            value=self.value,
            raw=self.raw,
        )
        return d


def ist_now() -> datetime:
    return datetime.now(IST)
