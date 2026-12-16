"""Fyers refuses more than 50 symbols in one quotes request, so the adapter batches them."""

from unittest.mock import AsyncMock, MagicMock

import pytest

from brokers.fyers_adapter import FyersAdapter


@pytest.mark.asyncio
async def test_quotes_are_requested_in_batches_of_50(monkeypatch) -> None:
    a = FyersAdapter()
    sent: list[list[str]] = []

    async def request(method, path, params=None, **kw):
        syms = params["symbols"].split(",")
        sent.append(syms)
        resp = MagicMock(status_code=200 if len(syms) <= 50 else 400)
        resp._syms = syms
        return resp

    a._http = MagicMock()
    a._http.request = AsyncMock(side_effect=request)
    a._safe_json = MagicMock(side_effect=lambda r: {"d": [{"n": s, "v": {"symbol": s, "lp": 10}} for s in r._syms]})
    a._normalize_quote = MagicMock(side_effect=lambda item, orig: orig)
    yahoo = AsyncMock(side_effect=AssertionError("Yahoo should not be needed"))
    monkeypatch.setattr("providers.yahoo.fetch_quotes", yahoo)

    symbols = [f"NSE:S{i}-EQ" for i in range(64)]
    out = await a.get_quotes(symbols)

    assert [len(c) for c in sent] == [50, 14]
    assert len(out) == 64


@pytest.mark.asyncio
async def test_only_the_failed_batch_falls_back(monkeypatch) -> None:
    a = FyersAdapter()
    calls = {"n": 0}

    async def request(method, path, params=None, **kw):
        calls["n"] += 1
        resp = MagicMock(status_code=200 if calls["n"] == 1 else 500)
        resp._syms = params["symbols"].split(",")
        return resp

    a._http = MagicMock()
    a._http.request = AsyncMock(side_effect=request)
    a._safe_json = MagicMock(side_effect=lambda r: {"d": [{"n": s, "v": {"symbol": s}} for s in r._syms]})
    a._normalize_quote = MagicMock(side_effect=lambda item, orig: orig)
    yahoo = AsyncMock(return_value=["y"])
    monkeypatch.setattr("providers.yahoo.fetch_quotes", yahoo)

    symbols = [f"NSE:S{i}-EQ" for i in range(60)]
    out = await a.get_quotes(symbols)

    assert len(out) == 51
    assert yahoo.await_args.args[0] == symbols[50:]
