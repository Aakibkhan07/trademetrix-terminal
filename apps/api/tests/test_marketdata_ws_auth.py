"""Market-data socket auth and Fyers rejected-symbol handling."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from brokers.fyers_adapter import FyersAdapter
from core.security import create_access_token
from routes.v1_marketdata import router


def _client() -> TestClient:
    app = FastAPI()
    app.include_router(router, prefix="/api/v1")
    return TestClient(app)


def test_ws_accepts_token_message_without_cookie():
    token = create_access_token("user-1")
    with _client().websocket_connect("/api/v1/marketdata/ws") as ws:
        ws.send_json({"action": "auth", "token": token})
        assert ws.receive_json() == {"type": "authenticated"}


def test_ws_accepts_session_cookie_without_message():
    client = _client()
    client.cookies.set("tm_session", create_access_token("user-1"))
    with client.websocket_connect("/api/v1/marketdata/ws") as ws:
        assert ws.receive_json() == {"type": "authenticated"}


def test_ws_rejects_bad_token():
    with _client().websocket_connect("/api/v1/marketdata/ws") as ws:
        ws.send_json({"action": "auth", "token": "not-a-jwt"})
        with pytest.raises(WebSocketDisconnect) as exc:
            ws.receive_json()
        assert exc.value.code == 1008


def test_ws_rejects_subscribe_before_auth():
    with _client().websocket_connect("/api/v1/marketdata/ws") as ws:
        ws.send_json({"action": "subscribe", "symbols": ["NSE:NIFTY50-INDEX"]})
        with pytest.raises(WebSocketDisconnect) as exc:
            ws.receive_json()
        assert exc.value.code == 1008


class _FakeWs:
    def __init__(self):
        self.calls: list[list[str]] = []

    def subscribe(self, symbols):
        self.calls.append(list(symbols))


def test_rejected_symbol_is_dropped_and_rest_of_batch_resubscribed():
    a = FyersAdapter()
    ws = _FakeWs()
    a._ws_instance = ws
    a._running = True
    pending = a.subscribe_symbols(["BSE:SENSEX26D1784800PE", "NSE:TATAMOTORS-EQ"])
    assert pending == []
    assert ws.calls == [["BSE:SENSEX26D1784800PE", "NSE:TATAMOTORS-EQ"]]

    a._note_sub_error({"code": -300, "type": "sub", "invalid_symbols": ["NSE:TATAMOTORS-EQ"]})
    a._flush_resub(ws)
    assert ws.calls[-1] == ["BSE:SENSEX26D1784800PE"]

    # A later request for the rejected symbol is not sent again and is not retried.
    before = len(ws.calls)
    assert a.subscribe_symbols(["NSE:TATAMOTORS-EQ"]) == []
    assert len(ws.calls) == before


def test_non_subscribe_errors_are_ignored_by_rejection_tracking():
    a = FyersAdapter()
    a._note_sub_error("connection lost")
    a._note_sub_error({"code": -300, "message": "Too many requests", "type": "sub"})
    assert a._invalid_ws_symbols == set()


class _RejectingWs(_FakeWs):
    """Fyers can answer "invalid symbol" before subscribe() returns."""

    def __init__(self, adapter, bad):
        super().__init__()
        self.adapter = adapter
        self.bad = bad

    def subscribe(self, symbols):
        super().subscribe(symbols)
        if self.bad in symbols:
            self.adapter._note_sub_error({"type": "sub", "invalid_symbols": [self.bad]})


def test_rejection_that_arrives_during_subscribe_still_resubscribes_the_rest():
    a = FyersAdapter()
    ws = _RejectingWs(a, "NSE:TATAMOTORS-EQ")
    a._ws_instance = ws
    a._running = True
    a.subscribe_symbols(["BSE:SENSEX26D1783700PE", "NSE:TATAMOTORS-EQ"])
    a._flush_resub(ws)
    assert ws.calls[-1] == ["BSE:SENSEX26D1783700PE"]


def test_feed_status_reports_tick_age():
    import time

    from market.data_socket import shared_socket

    shared_socket._last_tick_time["NSE:NIFTY50-INDEX"] = int(time.time() * 1000) - 2000
    status = shared_socket.feed_status(["NSE:NIFTY50-INDEX", "NSE:UNSEEN-EQ"])
    assert 1.5 <= status["seconds_since_last_tick"]["NSE:NIFTY50-INDEX"] <= 5
    assert status["seconds_since_last_tick"]["NSE:UNSEEN-EQ"] is None
    assert "running_feeds" in status and "total_ticks" in status


def test_feed_status_endpoint_needs_sign_in():
    assert _client().get("/api/v1/marketdata/feed/status").status_code == 401


def test_fyers_update_without_ltp_is_not_a_tick():
    a = FyersAdapter()
    assert a._parse_sdk_tick({"symbol": "NSE:NIFTY50-INDEX", "bid_price": 1.0}) is None
    assert a._parse_sdk_tick({"symbol": "NSE:NIFTY50-INDEX", "ltp": 0}) is None
    t = a._parse_sdk_tick({"symbol": "NSE:NIFTY50-INDEX", "ltp": 25705.1})
    assert t is not None and t.last_price == 25705.1


def test_candle_aggregator_ignores_zero_price_ticks():
    from datetime import UTC, datetime

    from core.models import Exchange, Tick
    from market.candle_aggregator import CandleAggregator

    agg = CandleAggregator("NSE:NIFTY50-INDEX", "5m")

    def tick(p, minute):
        return Tick(symbol="NSE:NIFTY50-INDEX", exchange=Exchange.NSE, last_price=p,
                    timestamp=datetime(2026, 12, 16, 9, minute, tzinfo=UTC))

    assert agg.add_tick(tick(25700, 0)) is None
    assert agg.add_tick(tick(0, 1)) is None
    assert agg.add_tick(tick(25690, 2)) is None
    candle = agg.add_tick(tick(25710, 5))
    assert candle is not None and candle.low == 25690 and candle.high == 25700
