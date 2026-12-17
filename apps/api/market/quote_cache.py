"""Short-lived quote cache that keeps quotes live from the tick stream.

Every open screen polls /marketdata/quote every few seconds, and each poll used to
make a REST call to the broker (250-350 ms from the free Render instance). The
WebSocket feed already delivers every index tick, so a quote fetched in the last
minute only needs its last price refreshed from the newest tick.

- A REST quote younger than ``QUOTE_FRESH_SEC`` is returned as is.
- Up to ``QUOTE_BASE_SEC`` old, it is returned with the last price (and bid, ask,
  volume when the tick carries them) taken from a tick at most ``TICK_FRESH_SEC``
  old, so open/high/low/close stay from the broker and the price stays live.
- Otherwise the caller fetches again.
"""
from __future__ import annotations

import time

from core.models import Quote, Tick

QUOTE_FRESH_SEC = 3.0
QUOTE_BASE_SEC = 60.0
TICK_FRESH_SEC = 10.0
_MAX_ENTRIES = 500

_quotes: dict[str, tuple[float, Quote]] = {}


def remember(quotes: list[Quote], now: float | None = None) -> None:
    now = time.time() if now is None else now
    for q in quotes:
        if q.last_price and float(q.last_price) > 0:
            _quotes[q.symbol] = (now, q)
    while len(_quotes) > _MAX_ENTRIES:
        _quotes.pop(next(iter(_quotes)), None)


def cached_quote(
    symbol: str,
    tick: Tick | None,
    tick_age_sec: float | None,
    now: float | None = None,
) -> Quote | None:
    entry = _quotes.get(symbol)
    if entry is None:
        return None
    now = time.time() if now is None else now
    stored_at, quote = entry
    age = now - stored_at
    if age <= QUOTE_FRESH_SEC:
        return quote
    if age > QUOTE_BASE_SEC:
        return None
    if tick is None or tick_age_sec is None or tick_age_sec > TICK_FRESH_SEC:
        return None
    if not tick.last_price or float(tick.last_price) <= 0:
        return None
    price = float(tick.last_price)
    update: dict = {"last_price": price, "timestamp": tick.timestamp}
    if quote.high and price > quote.high:
        update["high"] = price
    if quote.low and price < quote.low:
        update["low"] = price
    if tick.bid:
        update["bid"] = tick.bid
    if tick.ask:
        update["ask"] = tick.ask
    if tick.volume:
        update["volume"] = tick.volume
    return quote.model_copy(update=update)


def clear() -> None:
    _quotes.clear()
