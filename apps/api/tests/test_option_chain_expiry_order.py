"""The Fyers option chain lists expiries nearest first, whatever order Fyers sends them in.

The UI takes the first code as the nearest expiry and finds the monthly contract by walking
forward, so an unsorted list put a far expiry first on the Backtest and Trade pages.
"""
from __future__ import annotations

import pytest


class _Resp:
    def __init__(self, payload):
        self._payload = payload

    def json(self):
        return self._payload


class _Transport:
    def __init__(self, payload):
        self.payload = payload

    async def request(self, *args, **kwargs):
        return _Resp(self.payload)


class _Exec:
    data = [{"encrypted_api_key": "k", "encrypted_access_token": "t"}]


@pytest.mark.asyncio
async def test_fyers_expiries_come_back_nearest_first(monkeypatch):
    import brokers.fyers_http as fh
    import core.db as db
    import core.security as sec
    from market.option_chain import OptionChainEngine

    payload = {
        "s": "ok",
        "data": {
            "expiryData": [
                {"date": "30-12-2026", "expiry": "3"},
                {"date": "17-12-2026", "expiry": "1"},
                {"date": "27-01-2027", "expiry": "4"},
                {"date": "24-12-2026", "expiry": "2"},
            ],
            "optionsChain": [
                {"strike_price": 25700, "option_type": "CE", "ltp": 120.5},
                {"strike_price": 25700, "option_type": "PE", "ltp": 98.0},
            ],
        },
    }

    async def _async_supabase(fn):
        return _Exec()

    monkeypatch.setattr(db, "get_supabase", lambda: None)
    monkeypatch.setattr(db, "async_supabase", _async_supabase)
    monkeypatch.setattr(sec, "decrypt_broker_credentials", lambda v: v)
    monkeypatch.setattr(fh, "get_transport", lambda cid, tok: _Transport(payload))

    eng = OptionChainEngine.__new__(OptionChainEngine)
    result = await eng._fetch_fyers_option_chain("NIFTY")

    assert result is not None
    assert result["expiries"] == ["17DEC", "24DEC", "30DEC", "27JAN"]
    assert result["expiry"] == "17DEC"
