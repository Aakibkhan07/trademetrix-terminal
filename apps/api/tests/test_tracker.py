"""Trade Tracker: read-only trade-book sync for Fyers v3 and Dhan v2.

What these tests pin down:

* the parsers turn documented trade-book payloads into the right rows (time zone, side,
  segment, product, dedupe key);
* the readers only ever issue a GET on the trade-book endpoint, and a rejected token is
  reported as an auth problem the client can fix by reconnecting;
* FIFO realised P&L matches hand-worked numbers, including partial closes, shorts and
  delivery sales of shares bought on an earlier day;
* the sync stores only new fills, notifies once per session for alert levels, and marks
  an expired token instead of crashing;
* the schedule syncs only on trading days, 09:15-15:30 IST plus one pass until 15:45;
* nothing in the tracker can reach an order-placing method.
"""

from __future__ import annotations

import pathlib
import re
from datetime import date, datetime

import pytest

from tracker import pnl, readers, sync
from tracker.models import IST, TradeRow

FYERS_TRADE = {
    "clientId": "XY12345", "orderDateTime": "02-Dec-2026 10:15:32", "orderNumber": "52612020012345",
    "exchangeOrderNo": "1100000012345678", "exchange": 10, "side": 1, "segment": 11, "orderType": 2,
    "fyToken": "101126120854321", "productType": "INTRADAY", "tradedQty": 65, "tradePrice": 187.5,
    "tradeValue": 12187.5, "tradeNumber": "25000123", "row": 1, "symbol": "NSE:NIFTY26D0825700CE",
}
DHAN_TRADE = {
    "dhanClientId": "1000000001", "orderId": "212212307731", "exchangeOrderId": "76036896",
    "exchangeTradeId": "", "transactionType": "SELL", "exchangeSegment": "NSE_FNO", "productType": "INTRADAY",
    "orderType": "MARKET", "tradingSymbol": "NIFTY-Dec2026-25700-CE", "securityId": "43210",
    "tradedQuantity": 65, "tradedPrice": 201.0, "createTime": "NA", "updateTime": "NA",
    "exchangeTime": "2026-12-02 10:41:05", "drvExpiryDate": "2026-12-08", "drvOptionType": "CALL",
    "drvStrikePrice": 25700.0,
}


# ---------------------------------------------------------------- parsers

def test_fyers_trade_parses_ist_time_side_segment_and_key():
    r = readers.parse_fyers_trade(FYERS_TRADE)
    assert r.traded_at == datetime(2026, 12, 2, 10, 15, 32, tzinfo=IST)
    assert r.session_date == date(2026, 12, 2)
    assert (r.side, r.segment, r.product, r.exchange) == ("BUY", "FO", "MIS", "NSE")
    assert r.broker_trade_key == "52612020012345:25000123"
    assert r.display_symbol == "NIFTY26D0825700CE"
    assert (r.quantity, r.price, r.value) == (65, 187.5, 12187.5)


def test_fyers_equity_symbol_drops_exchange_and_series():
    r = readers.parse_fyers_trade({**FYERS_TRADE, "symbol": "NSE:RELIANCE-EQ", "segment": 10, "side": -1, "productType": "CNC"})
    assert (r.display_symbol, r.segment, r.side, r.product) == ("RELIANCE", "EQ", "SELL", "CNC")


def test_fyers_trade_without_trade_number_is_rejected():
    with pytest.raises(ValueError):
        readers.parse_fyers_trade({**FYERS_TRADE, "tradeNumber": ""})


def test_dhan_trade_builds_option_name_and_a_key_that_does_not_rely_on_exchange_trade_id():
    r = readers.parse_dhan_trade(DHAN_TRADE)
    assert r.traded_at == datetime(2026, 12, 2, 10, 41, 5, tzinfo=IST)
    assert (r.side, r.segment, r.product, r.exchange) == ("SELL", "FO", "MIS", "NSE")
    assert r.display_symbol == "NIFTY 08 DEC 25700 CE"
    assert r.broker_trade_key == "212212307731::2026-12-02 10:41:05:65:201.00"
    # Two fills of the same order at different times stay distinct.
    other = readers.parse_dhan_trade({**DHAN_TRADE, "exchangeTime": "2026-12-02 10:41:06"})
    assert other.broker_trade_key != r.broker_trade_key


def test_dhan_trade_without_time_is_rejected():
    with pytest.raises(ValueError):
        readers.parse_dhan_trade({**DHAN_TRADE, "exchangeTime": "NA"})


# ---------------------------------------------------------------- readers are GET-only

class _Resp:
    def __init__(self, status: int, body):
        self.status_code, self._body = status, body

    def json(self):
        return self._body


class _FyersHttp:
    def __init__(self, resp):
        self.resp, self.calls = resp, []

    async def request(self, method, path, **kw):
        self.calls.append((method, path))
        return self.resp


class _FakeFyers:
    def __init__(self, resp):
        self._http = _FyersHttp(resp)


class _DhanClient:
    def __init__(self, resp):
        self.resp, self.calls = resp, []

    async def get(self, url, **kw):
        self.calls.append(("GET", url))
        return self.resp

    def __getattr__(self, name):  # any other verb would be a write
        raise AssertionError(f"tracker must not call {name}()")


class _FakeDhan:
    _base_url = "https://api.dhan.co/v2"

    def __init__(self, resp):
        self.client = _DhanClient(resp)

    async def _get_client(self):
        return self.client

    def _headers(self):
        return {"access-token": "t"}


async def test_fyers_reader_issues_one_get_on_the_tradebook():
    a = _FakeFyers(_Resp(200, {"s": "ok", "tradeBook": [FYERS_TRADE, {"bad": 1}]}))
    rows = await readers.fetch_fyers_tradebook(a)
    assert a._http.calls == [("GET", "/api/v3/tradebook")]
    assert [r.broker_trade_key for r in rows] == ["52612020012345:25000123"]  # unparseable row skipped


async def test_fyers_reader_maps_a_rejected_token_to_auth_error():
    with pytest.raises(readers.TrackerAuthError):
        await readers.fetch_fyers_tradebook(_FakeFyers(_Resp(401, {})))
    with pytest.raises(readers.TrackerAuthError):
        await readers.fetch_fyers_tradebook(_FakeFyers(_Resp(200, {"s": "error", "message": "Could not authenticate the user"})))
    with pytest.raises(readers.TrackerFetchError):
        await readers.fetch_fyers_tradebook(_FakeFyers(_Resp(200, {"s": "error", "message": "service unavailable"})))


async def test_dhan_reader_issues_one_get_on_trades():
    a = _FakeDhan(_Resp(200, [DHAN_TRADE]))
    rows = await readers.fetch_dhan_tradebook(a)
    assert a.client.calls == [("GET", "https://api.dhan.co/v2/trades")]
    assert len(rows) == 1 and rows[0].side == "SELL"


async def test_dhan_reader_maps_403_to_auth_error():
    with pytest.raises(readers.TrackerAuthError):
        await readers.fetch_dhan_tradebook(_FakeDhan(_Resp(403, {})))


async def test_readers_read_through_the_circuit_breaker_wrapper():
    # create_broker wraps adapters in CircuitBreakerBroker, which does not forward the
    # adapter internals the readers use; reading through it raised AttributeError.
    from brokers.circuit_breaker_broker import CircuitBreakerBroker

    fy = _FakeFyers(_Resp(200, {"s": "ok", "tradeBook": [FYERS_TRADE]}))
    fy.broker_name = "fyers"
    rows = await readers.fetch_fyers_tradebook(CircuitBreakerBroker(fy, breaker_name="test_tracker_fyers"))
    assert fy._http.calls == [("GET", "/api/v3/tradebook")]
    assert len(rows) == 1

    dh = _FakeDhan(_Resp(200, [DHAN_TRADE]))
    dh.broker_name = "dhan"
    rows = await readers.fetch_dhan_tradebook(CircuitBreakerBroker(dh, breaker_name="test_tracker_dhan"))
    assert dh.client.calls == [("GET", "https://api.dhan.co/v2/trades")]
    assert len(rows) == 1


def test_no_tracker_code_can_reach_an_order_method():
    root = pathlib.Path(__file__).resolve().parents[1]
    files = list((root / "tracker").glob("*.py")) + [root / "routes" / "v1_tracker.py"]
    forbidden = re.compile(r"\.(place_order|modify_order|cancel_order|place_bracket|exit_position|square_off)\s*\(")
    offenders = [f.name for f in files if forbidden.search(f.read_text())]
    assert offenders == []


# ---------------------------------------------------------------- FIFO P&L

def _f(key, side, qty, price, t, product="MIS", symbol="X"):
    return pnl.Fill(key, "fyers", symbol, product, side, qty, price, f"2026-12-02T{t}+05:30")


def test_long_round_trip_realises_on_the_exit():
    r = pnl.compute([_f("a", "BUY", 65, 187.5, "10:15:32"), _f("b", "SELL", 65, 201.0, "10:41:05")])
    assert r.realised_by_fill == {"a": 0.0, "b": 877.5}
    assert r.positions == []


def test_short_round_trip_and_partial_fifo_close():
    r = pnl.compute([
        _f("s1", "SELL", 100, 50.0, "09:30:00"),
        _f("s2", "SELL", 100, 52.0, "09:31:00"),
        _f("b1", "BUY", 150, 49.0, "10:00:00"),  # closes 100 @50 (+100) and 50 @52 (+150)
    ])
    assert r.realised_by_fill["b1"] == 250.0
    assert len(r.positions) == 1
    p = r.positions[0]
    assert (p.quantity, p.avg_price) == (-50, 52.0)


def test_flip_from_long_to_short_in_one_fill():
    r = pnl.compute([_f("b", "BUY", 10, 100.0, "09:20:00"), _f("s", "SELL", 15, 110.0, "09:40:00")])
    assert r.realised_by_fill["s"] == 100.0
    assert (r.positions[0].quantity, r.positions[0].avg_price) == (-5, 110.0)


def test_delivery_sale_of_earlier_shares_is_not_a_short():
    r = pnl.compute([_f("d", "SELL", 20, 1353.3, "11:00:00", product="CNC")])
    assert r.holding_sales == {"d"}
    assert r.positions == [] and r.realised_total == 0.0


def test_products_and_symbols_are_netted_separately():
    r = pnl.compute([
        _f("1", "BUY", 10, 100.0, "09:20:00", product="MIS"),
        _f("2", "SELL", 10, 105.0, "09:30:00", product="NRML"),
    ])
    assert r.realised_total == 0.0
    assert sorted(p.quantity for p in r.positions) == [-10, 10]


# ---------------------------------------------------------------- sync

class _Mem:
    """In-memory stand-in for tracker.store."""

    def __init__(self):
        self.trades: dict[tuple, dict] = {}
        self.states: dict[tuple, dict] = {}
        self.notes: list[tuple] = []
        self.levels = {"daily_loss_alert": 500, "trades_alert": 0, "last_loss_alert_session": None, "last_trades_alert_session": None}

    async def insert_new(self, user_id, rows):
        new = [r for r in rows if (user_id, r.broker, r.broker_trade_key) not in self.trades]
        for r in new:
            self.trades[(user_id, r.broker, r.broker_trade_key)] = r.to_db(user_id)
        return new

    async def set_sync_state(self, user_id, broker, status, error="", trades_today=None):
        self.states[(user_id, broker)] = {"status": status, "error": error}

    async def add_notification(self, user_id, kind, title, body):
        self.notes.append((kind, title, body))

    async def get_alert_levels(self, user_id):
        return dict(self.levels)

    async def save_alert_levels(self, user_id, **f):
        self.levels.update(f)
        return self.levels

    async def session_trades(self, user_id, session, broker=None):
        return [v for (u, _b, _k), v in self.trades.items() if u == user_id and v["session_date"] == session.isoformat()]

    async def user_email(self, user_id):
        return ""


@pytest.fixture
def mem(monkeypatch):
    m = _Mem()
    for name in ("insert_new", "set_sync_state", "add_notification", "get_alert_levels", "save_alert_levels", "session_trades", "user_email"):
        monkeypatch.setattr(sync.store, name, getattr(m, name))

    class _TM:
        def __init__(self, user_id, broker):
            self.broker = broker

        async def get_session(self):
            return {"access_token": "t", "client_id": "c"}

    class _Adapter:
        async def authenticate(self, session):
            return None

    monkeypatch.setattr(sync, "TokenManager", _TM)
    monkeypatch.setattr(sync, "create_broker", lambda b: _Adapter())
    return m


async def test_sync_stores_only_new_fills_and_alerts_once(mem, monkeypatch):
    book = [readers.parse_dhan_trade({**DHAN_TRADE, "transactionType": "BUY", "tradedPrice": 201.0, "exchangeTime": "2026-12-02 10:00:00"})]

    async def reader(_adapter):
        return list(book)

    monkeypatch.setitem(sync.READERS, "dhan", reader)
    svc = sync.TrackerSyncService()

    r1 = await svc.sync_user_broker("u1", "dhan")
    assert (r1.status, r1.fetched, r1.new) == ("ok", 1, 1)

    # Same book again: nothing new, no new notifications.
    notes_before = len(mem.notes)
    r2 = await svc.sync_user_broker("u1", "dhan")
    assert (r2.new, len(mem.notes)) == (0, notes_before)

    # A losing exit arrives: -65 * 10 = -650 crosses the 500 alert level once.
    book.append(readers.parse_dhan_trade({**DHAN_TRADE, "tradedPrice": 191.0, "exchangeTime": "2026-12-02 10:30:00"}))
    await svc.sync_user_broker("u1", "dhan")
    assert [n for n in mem.notes if n[0] == "loss_alert"] and mem.levels["last_loss_alert_session"] == "2026-12-02"
    book.append(readers.parse_dhan_trade({**DHAN_TRADE, "transactionType": "BUY", "exchangeTime": "2026-12-02 11:00:00"}))
    await svc.sync_user_broker("u1", "dhan")
    assert len([n for n in mem.notes if n[0] == "loss_alert"]) == 1
    assert sum(1 for n in mem.notes if n[0] == "fill") == 3


async def test_expired_token_is_recorded_not_raised(mem, monkeypatch):
    async def reader(_adapter):
        raise readers.TrackerAuthError("Dhan rejected the token (HTTP 401)")

    monkeypatch.setitem(sync.READERS, "dhan", reader)
    r = await sync.TrackerSyncService().sync_user_broker("u1", "dhan")
    assert r.status == "token_expired"
    assert mem.states[("u1", "dhan")]["status"] == "token_expired"


async def test_unsupported_broker_is_skipped(mem):
    r = await sync.TrackerSyncService().sync_user_broker("u1", "zerodha")
    assert r.status == "unsupported"


# ---------------------------------------------------------------- schedule

@pytest.mark.parametrize("when,holidays,expected", [
    ("2026-12-02T09:14:00", [], "idle"),        # before the open
    ("2026-12-02T09:15:00", [], "sync"),
    ("2026-12-02T15:30:00", [], "sync"),
    ("2026-12-02T15:40:00", [], "sync"),        # the one final pass
    ("2026-12-02T16:00:00", [], "idle"),
    ("2026-12-05T11:00:00", [], "idle"),        # Saturday
    ("2026-12-25T11:00:00", ["2026-12-25"], "idle"),  # Christmas
])
def test_schedule_follows_nse_hours(monkeypatch, when, holidays, expected):
    from market.status import market_status_service

    monkeypatch.setattr(market_status_service, "_holidays", holidays, raising=False)
    monkeypatch.setattr(sync, "ist_now", lambda: datetime.fromisoformat(when).replace(tzinfo=IST))
    assert sync.TrackerSyncService().next_action() == expected


def test_final_pass_runs_once(monkeypatch):
    monkeypatch.setattr(sync, "ist_now", lambda: datetime(2026, 12, 2, 15, 35, tzinfo=IST))
    svc = sync.TrackerSyncService()
    assert [svc.next_action(), svc.next_action()] == ["sync", "idle"]


# ---------------------------------------------------------------- API

async def test_trades_endpoint_returns_rows_with_realised_pnl(client, auth_headers, monkeypatch):
    rows = [
        readers.parse_dhan_trade({**DHAN_TRADE, "transactionType": "BUY", "tradedPrice": 190.0, "exchangeTime": "2026-12-02 10:00:00"}).to_db("u"),
        readers.parse_dhan_trade({**DHAN_TRADE, "tradedPrice": 201.0}).to_db("u"),
    ]

    async def session_trades(user_id, session, broker=None):
        return sorted(rows, key=lambda r: r["traded_at"], reverse=True)

    monkeypatch.setattr("tracker.store.session_trades", session_trades)
    resp = await client.get("/api/v1/tracker/trades?session=2026-12-02", headers=auth_headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["count"] == 2
    exit_row = next(t for t in body["trades"] if t["side"] == "SELL")
    assert exit_row["realised_pnl"] == 715.0  # (201 - 190) * 65
    assert exit_row["symbol"] == "NIFTY 08 DEC 25700 CE"


async def test_admin_clients_summarises_per_client(client, auth_headers, monkeypatch):
    rows = [
        readers.parse_dhan_trade({**DHAN_TRADE, "transactionType": "BUY", "tradedPrice": 190.0, "exchangeTime": "2026-12-02 10:00:00"}).to_db("u1"),
        readers.parse_dhan_trade({**DHAN_TRADE, "tradedPrice": 201.0}).to_db("u1"),
        readers.parse_fyers_trade(FYERS_TRADE).to_db("u2"),
    ]

    async def session_trades(user_id, session, broker=None):
        return [r for r in rows if user_id in (None, r["user_id"])]

    monkeypatch.setattr("tracker.store.session_trades", session_trades)
    resp = await client.get("/api/v1/tracker/admin/clients?session=2026-12-02", headers=auth_headers)
    assert resp.status_code in (200, 403), resp.text  # 403 if the test user is not an admin
    if resp.status_code == 200:
        clients = {c["user_id"]: c for c in resp.json()["clients"]}
        assert clients["u1"]["realised_pnl"] == 715.0 and clients["u1"]["trades"] == 2
        assert clients["u2"]["trades"] == 1 and clients["u2"]["realised_pnl"] == 0.0
