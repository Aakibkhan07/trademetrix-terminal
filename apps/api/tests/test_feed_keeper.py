"""Market feed keeper: picks a usable broker login and restarts a running feed only after a re-auth."""

from datetime import UTC, datetime, timedelta

import pytest

from brokers.fyers_adapter import FyersAdapter
from market import feed_keeper

NOW = datetime(2026, 12, 16, 7, 0, tzinfo=UTC)  # 12:30 IST, Wednesday


def _row(user="u1", broker="fyers", updated="2026-12-16T05:00:00+00:00", **kw):
    row = {
        "user_id": user,
        "broker": broker,
        "is_active": True,
        "token_status": "valid",
        "token_expires_at": (NOW + timedelta(hours=10)).isoformat(),
        "updated_at": updated,
        "encrypted_access_token": "enc",
        "encrypted_secret_key": None,
    }
    row.update(kw)
    return row


def test_feed_window():
    assert feed_keeper.in_feed_window(NOW)
    # 08:00 IST: before the window
    assert not feed_keeper.in_feed_window(datetime(2026, 12, 16, 2, 30, tzinfo=UTC))
    # 16:00 IST: after the window
    assert not feed_keeper.in_feed_window(datetime(2026, 12, 16, 10, 30, tzinfo=UTC))
    # Saturday
    assert not feed_keeper.in_feed_window(datetime(2026, 12, 19, 7, 0, tzinfo=UTC))


def test_pick_owner_skips_unusable_logins(monkeypatch):
    monkeypatch.delenv("FEED_OWNER_USER_ID", raising=False)
    rows = [
        _row("expired", token_expires_at=(NOW - timedelta(minutes=1)).isoformat(), updated="2026-12-16T06:59:00+00:00"),
        _row("no_token", encrypted_access_token=None, updated="2026-12-16T06:58:00+00:00"),
        _row("inactive", is_active=False, updated="2026-12-16T06:57:00+00:00"),
        _row("bad_status", token_status="expired", updated="2026-12-16T06:56:00+00:00"),
        _row("other_broker", broker="zerodha", updated="2026-12-16T06:55:00+00:00"),
        _row("good", updated="2026-12-16T05:00:00+00:00"),
    ]
    assert feed_keeper.pick_feed_owner(rows, NOW) == ("good", "fyers")


def test_pick_owner_none_and_pinned(monkeypatch):
    monkeypatch.delenv("FEED_OWNER_USER_ID", raising=False)
    assert feed_keeper.pick_feed_owner([], NOW) is None
    rows = [_row("a", updated="2026-12-16T06:00:00+00:00"), _row("b", updated="2026-12-16T05:00:00+00:00")]
    assert feed_keeper.pick_feed_owner(rows, NOW) == ("a", "fyers")
    monkeypatch.setenv("FEED_OWNER_USER_ID", "b")
    assert feed_keeper.pick_feed_owner(rows, NOW) == ("b", "fyers")


def test_dhan_login_with_secret_key_counts(monkeypatch):
    monkeypatch.delenv("FEED_OWNER_USER_ID", raising=False)
    rows = [_row("d", broker="dhan", encrypted_access_token=None, encrypted_secret_key="enc")]
    assert feed_keeper.pick_feed_owner(rows, NOW) == ("d", "dhan")


class _FakeSocket:
    def __init__(self, running=None, cipher=None):
        self.running = list(running or [])
        self.started = []
        self.stopped = []
        self.cipher = cipher

    def running_feeds(self):
        return list(self.running)

    def feed_token_hash(self, broker):
        from market.data_socket import token_fingerprint

        return token_fingerprint(self.cipher)

    async def stop_broker_feed(self, broker):
        self.stopped.append(broker)
        self.running.remove(broker)

    async def start_broker_feed(self, user_id, broker_type, symbols):
        self.started.append((user_id, broker_type, len(symbols)))
        self.running.append(broker_type)


@pytest.mark.asyncio
async def test_ensure_feed_leaves_running_feed_alone(monkeypatch):
    import market.data_socket as ds

    monkeypatch.delenv("FEED_OWNER_USER_ID", raising=False)
    fake = _FakeSocket(running=["fyers"], cipher="tok")
    monkeypatch.setattr(feed_keeper, "_row_token", lambda r: "tok")
    monkeypatch.setattr(ds, "shared_socket", fake)

    async def rows():
        return [_row("owner", token_expires_at=(datetime.now(UTC) + timedelta(hours=5)).isoformat())]

    monkeypatch.setattr(feed_keeper, "_load_credential_rows", rows)
    assert await feed_keeper.ensure_feed_running() == "fyers"
    assert fake.started == [] and fake.stopped == []


@pytest.mark.asyncio
async def test_ensure_feed_restarts_after_reauth(monkeypatch):
    import market.alert_checker as ac
    import market.data_socket as ds

    monkeypatch.delenv("FEED_OWNER_USER_ID", raising=False)
    fake = _FakeSocket(running=["fyers"], cipher="old-expired-token")
    monkeypatch.setattr(feed_keeper, "_row_token", lambda r: "fresh-token")
    monkeypatch.setattr(ds, "shared_socket", fake)

    async def rows():
        return [_row("owner", token_expires_at=(datetime.now(UTC) + timedelta(hours=5)).isoformat())]

    async def noop():
        return None

    monkeypatch.setattr(feed_keeper, "_load_credential_rows", rows)
    monkeypatch.setattr(ac, "start_alert_checker", noop)
    assert await feed_keeper.ensure_feed_running() == "fyers"
    assert fake.stopped == ["fyers"]
    assert fake.started and fake.started[0][:2] == ("owner", "fyers")


@pytest.mark.asyncio
async def test_ensure_feed_starts_when_stopped(monkeypatch):
    import market.alert_checker as ac
    import market.data_socket as ds

    monkeypatch.delenv("FEED_OWNER_USER_ID", raising=False)
    fake = _FakeSocket()
    monkeypatch.setattr(ds, "shared_socket", fake)

    async def rows():
        return [_row("owner", token_expires_at=(datetime.now(UTC) + timedelta(hours=5)).isoformat())]

    async def noop():
        return None

    monkeypatch.setattr(feed_keeper, "_load_credential_rows", rows)
    monkeypatch.setattr(ac, "start_alert_checker", noop)
    assert await feed_keeper.ensure_feed_running() == "fyers"
    assert fake.started and fake.started[0][:2] == ("owner", "fyers")


def test_default_symbols_drop_demerged_tata_motors():
    syms = feed_keeper.default_feed_symbols()
    assert "NSE:TATAMOTORS-EQ" not in syms
    assert "BSE:SENSEX-INDEX" in syms and "NSE:NIFTY50-INDEX" in syms


def test_sensex_streams_from_fyers_not_yahoo():
    symbols = ["NSE:NIFTY50-INDEX", "BSE:SENSEX-INDEX", "NSE:INDIAVIX-INDEX",
               "NSE:NIFTYIT-INDEX", "NSE:NIFTYGSEC-INDEX", "NSE:RELIANCE-EQ"]
    ws = [FyersAdapter._ws_symbol(s) for s in symbols]
    main, sector, yahoo = FyersAdapter._split_ws_symbols(symbols, ws)
    assert "BSE:SENSEX-INDEX" in main
    assert "NSE:INDIAVIX-INDEX" in main
    assert "NSE:RELIANCE-EQ" in main
    assert sector == ["NSE:NIFTYIT-INDEX", "NSE:NIFTYGSEC-INDEX"]
    assert yahoo == []


def test_login_changed_restarts_only_for_a_new_token(monkeypatch):
    from market.data_socket import token_fingerprint

    monkeypatch.delenv("FEED_OWNER_USER_ID", raising=False)
    rows = [_row("u1", encrypted_access_token="cipher-a")]
    plain = {"cipher-a": "new-token", "cipher-b": "new-token"}

    def token_of(r):
        return plain[r["encrypted_access_token"]]

    old, new = token_fingerprint("old-expired-token"), token_fingerprint("new-token")
    # Feed started with the old (expired) token, then the user re-authed.
    assert feed_keeper.login_changed(rows, "fyers", old, NOW, token_of)
    # Same token: leave the running feed alone.
    assert not feed_keeper.login_changed(rows, "fyers", new, NOW, token_of)
    # Same token re-encrypted (new ciphertext): still no restart.
    rows_b = [_row("u1", encrypted_access_token="cipher-b")]
    assert not feed_keeper.login_changed(rows_b, "fyers", new, NOW, token_of)
    # Unknown start token, or the newest login is another broker: no restart.
    assert not feed_keeper.login_changed(rows, "fyers", None, NOW, token_of)
    assert not feed_keeper.login_changed(rows, "dhan", old, NOW, token_of)
    # The new login is itself unusable: no restart.
    expired = [_row("u1", encrypted_access_token="cipher-a",
                    token_expires_at=(NOW - timedelta(minutes=1)).isoformat())]
    assert not feed_keeper.login_changed(expired, "fyers", old, NOW, token_of)
