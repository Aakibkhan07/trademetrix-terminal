"""Realised P&L and open positions from a session's fills (FIFO).

Fills are grouped by broker, symbol and product. A fill that reduces an open lot realises
P&L against the oldest lot first. What is left open becomes a position.

Delivery (CNC) sells that close shares bought on an earlier day have no opening fill in
today's trade book. They are reported as a holding sale: no short position is invented
and no P&L is guessed, because the buy price lives in the client's holdings, not here.
"""

from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass


@dataclass
class Fill:
    key: str
    broker: str
    symbol: str
    product: str
    side: str  # BUY / SELL
    quantity: int
    price: float
    traded_at: str  # ISO; sorts chronologically


@dataclass
class Position:
    broker: str
    symbol: str
    product: str
    quantity: int  # +long / -short
    avg_price: float


@dataclass
class PnlResult:
    realised_by_fill: dict[str, float]  # fill key -> realised P&L (0.0 for opening fills)
    holding_sales: set[str]  # fill keys that sold delivery shares bought earlier
    positions: list[Position]

    @property
    def realised_total(self) -> float:
        return round(sum(self.realised_by_fill.values()), 2)


def compute(fills: list[Fill]) -> PnlResult:
    groups: dict[tuple[str, str, str], list[Fill]] = defaultdict(list)
    for f in fills:
        groups[(f.broker, f.symbol, f.product)].append(f)

    realised: dict[str, float] = {}
    holding_sales: set[str] = set()
    positions: list[Position] = []

    for (broker, symbol, product), group in groups.items():
        group.sort(key=lambda f: (f.traded_at, f.key))
        lots: deque[list[float]] = deque()  # [signed qty, price]
        for f in group:
            qty = f.quantity if f.side == "BUY" else -f.quantity
            pnl = 0.0
            while qty and lots and (lots[0][0] > 0) != (qty > 0):
                lot = lots[0]
                matched = min(abs(qty), abs(lot[0]))
                if lot[0] > 0:  # long lot closed by a sell
                    pnl += (f.price - lot[1]) * matched
                    lot[0] -= matched
                    qty += matched
                else:  # short lot closed by a buy
                    pnl += (lot[1] - f.price) * matched
                    lot[0] += matched
                    qty -= matched
                if lot[0] == 0:
                    lots.popleft()
            if qty:
                if product == "CNC" and qty < 0 and not lots:
                    holding_sales.add(f.key)  # selling shares held from an earlier day
                else:
                    lots.append([qty, f.price])
            realised[f.key] = round(pnl, 2)

        net = sum(lot[0] for lot in lots)
        if net:
            cost = sum(abs(lot[0]) * lot[1] for lot in lots)
            positions.append(Position(broker, symbol, product, int(net), round(cost / abs(net), 2)))

    return PnlResult(realised, holding_sales, positions)
