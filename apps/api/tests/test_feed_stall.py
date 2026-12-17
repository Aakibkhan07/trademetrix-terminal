"""A feed that stops ticking is restarted, and a Fyers reconnect resubscribes."""

from datetime import UTC, datetime

from brokers.fyers_adapter import FyersAdapter
from market import feed_keeper

OPEN = datetime(2026, 12, 17, 6, 50, tzinfo=UTC)  # Thursday 12:20 IST
CLOSED = datetime(2026, 12, 17, 11, 0, tzinfo=UTC)  # 16:30 IST


def test_stalled_when_no_probe_ticked_recently():
    ages = {"NSE:NIFTY50-INDEX": 400.0, "BSE:SENSEX-INDEX": None}
    assert feed_keeper.feed_stalled(ages, 1000, now=OPEN) is True


def test_not_stalled_when_one_probe_is_fresh():
    ages = {"NSE:NIFTY50-INDEX": 400.0, "BSE:SENSEX-INDEX": 2.0}
    assert feed_keeper.feed_stalled(ages, 1000, now=OPEN) is False


def test_not_stalled_outside_market_hours_or_just_started():
    ages = {"NSE:NIFTY50-INDEX": None, "BSE:SENSEX-INDEX": None}
    assert feed_keeper.feed_stalled(ages, 1000, now=CLOSED) is False
    assert feed_keeper.feed_stalled(ages, 30, now=OPEN) is False


class _FakeWS:
    def __init__(self):
        self.calls: list[list[str]] = []

    def subscribe(self, symbols):
        self.calls.append(list(symbols))


def _adapter() -> FyersAdapter:
    return FyersAdapter()


def test_reconnect_resends_every_batch_once():
    a = _adapter()
    a._remember_sent(["NSE:NIFTY50-INDEX", "BSE:SENSEX-INDEX"])
    a._remember_sent(["NSE:NIFTYIT-INDEX"])
    a._remember_sent(["NSE:NIFTY50-INDEX", "BSE:SENSEX26D1783200CE"])
    ws = _FakeWS()
    a._flush_resub(ws)
    assert ws.calls == []  # nothing until a reconnect
    a._note_reconnect()
    a._flush_resub(ws)
    assert ws.calls == [
        ["NSE:NIFTY50-INDEX", "BSE:SENSEX-INDEX"],
        ["NSE:NIFTYIT-INDEX"],
        ["BSE:SENSEX26D1783200CE"],
    ]
    a._flush_resub(ws)
    assert len(ws.calls) == 3  # only once per reconnect


def test_reconnect_skips_symbols_fyers_rejected():
    a = _adapter()
    a._remember_sent(["NSE:NIFTY50-INDEX", "NSE:NIFTYCONSR-INDEX"])
    a._invalid_ws_symbols.add("NSE:NIFTYCONSR-INDEX")
    a._note_reconnect()
    ws = _FakeWS()
    a._flush_resub(ws)
    assert ws.calls == [["NSE:NIFTY50-INDEX"]]
