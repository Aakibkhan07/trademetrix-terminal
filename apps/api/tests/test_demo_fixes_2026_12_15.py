"""Regressions for the bugs found by the 2026-12-15 end-to-end demo test.

1. Built-in backtests (/run, /run-v2) were saved without the user's id, so they never
   showed in backtest history and /{run_id}, /export, /trades 404'd for them.
2. A FAILED engine run (e.g. no candles) came back as HTTP 200 and the page drew an
   empty "0 trades" report with no error.
3. Yahoo intraday history: asking for more than Yahoo keeps (15m over 365 days) made it
   return nothing instead of the most recent part.
4. "Next open" was sent as 09:15+00:00 and rendered as 2:45 PM IST.
5. The Dhan master can be limited to chosen underlyings, and the download is streamed
   so a 512 MB instance can hold it.
6. Square-off config: a second save looked up a column that does not exist.
"""
from __future__ import annotations

import ast
import asyncio
import contextlib
import inspect
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi import HTTPException

API = Path(__file__).resolve().parents[1]


# ── 1. user id on built-in backtest runs ────────────────────────────────────────
def _backtest_config_calls(func_name: str) -> list[ast.Call]:
    tree = ast.parse((API / "routes" / "v1_backtest.py").read_text())
    fn = next(n for n in ast.walk(tree)
              if isinstance(n, ast.AsyncFunctionDef) and n.name == func_name)
    return [n for n in ast.walk(fn) if isinstance(n, ast.Call)
            and getattr(n.func, "id", "") == "BacktestConfig"]


@pytest.mark.parametrize("route", ["run_backtest_legacy", "run_backtest_v2", "run_backtest_v3"])
def test_every_run_route_records_the_owner(route: str) -> None:
    calls = _backtest_config_calls(route)
    assert calls, f"{route} builds no BacktestConfig"
    for call in calls:
        kw = {k.arg: ast.unparse(k.value) for k in call.keywords}
        assert kw.get("user_id") == "current_user.id", f"{route} does not pass the owner"


# ── 2. FAILED runs surface as errors ───────────────────────────────────────────
def test_failed_run_becomes_a_400_with_a_readable_reason() -> None:
    from backtest.models import BacktestConfig, BacktestResult, BacktestStatus
    from routes.v1_backtest import _raise_if_failed

    cfg = BacktestConfig(strategy_type="macd_cross", symbol="NIFTY", interval="15m", days=365)
    failed = BacktestResult(run_id="x", status=BacktestStatus.FAILED, config=cfg,
                            error="No candle data loaded")
    with pytest.raises(HTTPException) as exc:
        _raise_if_failed(failed)
    assert exc.value.status_code == 400
    assert "NIFTY 15m" in exc.value.detail and "1d" in exc.value.detail

    other = BacktestResult(run_id="y", status=BacktestStatus.FAILED, config=cfg,
                           error="Unknown strategy: foo")
    with pytest.raises(HTTPException) as exc:
        _raise_if_failed(other)
    assert exc.value.detail == "Unknown strategy: foo"

    ok = BacktestResult(run_id="z", status=BacktestStatus.COMPLETED, config=cfg)
    _raise_if_failed(ok)  # no exception


@pytest.mark.parametrize("route", ["run_backtest_legacy", "run_backtest_v2", "run_backtest_v3"])
def test_every_run_route_checks_for_failure_and_lets_the_400_through(route: str) -> None:
    import routes.v1_backtest as mod

    src = inspect.getsource(getattr(mod, route))
    assert "_raise_if_failed(result)" in src
    # the generic `except Exception` would turn the 400 into a 500 without this
    assert "except HTTPException:" in src


# ── 3. Yahoo intraday window ───────────────────────────────────────────────────
@pytest.mark.parametrize("days,interval,expected", [
    (365, "15m", "59d"), (60, "5m", "59d"), (30, "15m", "1mo"),
    (30, "1m", "7d"), (5, "1m", "1mo"), (1000, "1h", "729d"),
    (365, "1d", "1y"), (1825, "1d", "5y"),
])
def test_yahoo_period_never_exceeds_what_yahoo_keeps(days, interval, expected) -> None:
    from market.historical import _yahoo_period

    assert _yahoo_period(days, interval) == expected


def test_yahoo_fallback_passes_the_interval_to_the_period() -> None:
    from market.historical import HistoricalDataEngine

    src = inspect.getsource(HistoricalDataEngine._fetch_from_yahoo)
    assert "_yahoo_period(days, interval)" in src


# ── 4. Next open in IST ───────────────────────────────────────────────────────
def test_market_times_carry_the_ist_offset() -> None:
    from market.cache import market_cache
    from market.status import MarketStatusService

    svc = MarketStatusService()
    with contextlib.suppress(Exception):
        market_cache.put_market_status(None)  # type: ignore[arg-type]
    status = svc.get_market_status() if not market_cache.get_market_status() else None
    if status is None:  # a cached status from another test; compute directly
        from datetime import datetime

        from market.status import IST
        nxt = svc._next_market_open(datetime.now(IST))
        assert nxt is not None
        iso = nxt.isoformat()
    else:
        iso = status["next_open"]
    assert iso.endswith("+05:30"), iso
    assert "T09:15:00" in iso, iso


def test_next_open_is_after_now_and_on_a_weekday() -> None:
    from datetime import datetime

    from market.status import IST, MarketStatusService

    now = datetime.now(IST)
    nxt = MarketStatusService()._next_market_open(now)
    assert nxt is not None and nxt > now - timedelta(seconds=1)
    assert nxt.weekday() < 5
    assert nxt.utcoffset() == timedelta(hours=5, minutes=30)


# ── 5. Dhan master: underlying filter + streamed transport ─────────────────────
def _master_text() -> str:
    from tests.test_dhan_instruments import sample_master, to_csv

    return to_csv(sample_master())


def test_underlying_filter_keeps_only_the_chosen_contracts(monkeypatch) -> None:
    from core.config import settings
    from market.dhan_instruments import DhanInstrumentProvider

    text = _master_text()
    monkeypatch.setattr(settings, "dhan_master_underlyings", "nifty, BANKNIFTY")
    p = DhanInstrumentProvider(fetch=lambda u, t: text)
    asyncio.run(p.refresh())
    assert p.health.validation_status == "ok"
    unders = {c.underlying_symbol for c in p.dataset.contracts.values()}  # type: ignore[union-attr]
    assert unders == {"NIFTY", "BANKNIFTY"}
    assert p.resolve_index_option_lot_size("NIFTY") == 65
    # a stock option outside the filter is not resolvable -> blocked, never guessed
    assert p.resolve_by_trading_symbol("JSWSTEEL-Oct2026-1250-CE") is None


def test_no_filter_keeps_every_derivative(monkeypatch) -> None:
    from core.config import settings
    from market.dhan_instruments import DhanInstrumentProvider

    text = _master_text()
    monkeypatch.setattr(settings, "dhan_master_underlyings", "")
    p = DhanInstrumentProvider(fetch=lambda u, t: text)
    asyncio.run(p.refresh())
    unders = {c.underlying_symbol for c in p.dataset.contracts.values()}  # type: ignore[union-attr]
    assert {"NIFTY", "BANKNIFTY", "SENSEX", "JSWSTEEL"} <= unders


class _FakeResponse:
    def __init__(self, text: str, status: int = 200) -> None:
        self._text, self.status_code = text, status

    def iter_lines(self):
        yield from self._text.splitlines()


def _patch_stream(monkeypatch, text: str, status: int = 200) -> None:
    import httpx

    @contextlib.contextmanager
    def fake_stream(method, url, **kw):
        yield _FakeResponse(text, status)

    monkeypatch.setattr(httpx, "stream", fake_stream)


def test_streamed_fetch_drops_unwanted_rows_before_parsing(monkeypatch) -> None:
    from core.config import settings
    from market.dhan_instruments import DhanInstrumentProvider

    text = _master_text() * 1  # header + 9 rows
    _patch_stream(monkeypatch, text)
    monkeypatch.setattr(settings, "dhan_master_underlyings", "NIFTY")
    body = DhanInstrumentProvider._http_fetch("http://x/master.csv", 5)
    lines = [ln for ln in body.splitlines() if ln]
    assert lines[0].startswith("EXCH_ID")
    assert all(",NIFTY," in ln for ln in lines[1:]), lines
    assert "RELIANCE" not in body and "JSWSTEEL" not in body
    # and the streamed body installs the same dataset parse() builds from the full file
    p = DhanInstrumentProvider()
    p.install(p.parse(body))
    full = DhanInstrumentProvider(fetch=lambda u, t: text)
    asyncio.run(full.refresh())
    assert set(p.dataset.contracts) == set(full.dataset.contracts)  # type: ignore[union-attr]


def test_streamed_fetch_without_filter_still_drops_equity(monkeypatch) -> None:
    from core.config import settings
    from market.dhan_instruments import DhanInstrumentProvider

    _patch_stream(monkeypatch, _master_text())
    monkeypatch.setattr(settings, "dhan_master_underlyings", "")
    body = DhanInstrumentProvider._http_fetch("http://x/master.csv", 5)
    assert "RELIANCE" not in body and "JSWSTEEL" in body and "SENSEX" in body


def test_streamed_fetch_keeps_an_html_page_so_validation_rejects_it(monkeypatch) -> None:
    from market.dhan_instruments import DhanInstrumentProvider, DhanMasterValidationError

    html = "<!doctype html>\n<html><body>" + ("blocked " * 80) + "</body></html>\n"
    _patch_stream(monkeypatch, html)
    body = DhanInstrumentProvider._http_fetch("http://x/master.csv", 5)
    with pytest.raises(DhanMasterValidationError, match="HTML"):
        DhanInstrumentProvider()._validate_download(body)


def test_streamed_fetch_reports_http_errors(monkeypatch) -> None:
    from market.dhan_instruments import DhanInstrumentProvider, DhanMasterValidationError

    _patch_stream(monkeypatch, "", status=503)
    with pytest.raises(DhanMasterValidationError, match="HTTP 503"):
        DhanInstrumentProvider._http_fetch("http://x/master.csv", 5)


# ── 6. square-off config ─────────────────────────────────────────────────────
def test_squareoff_existence_check_reads_a_column_that_exists() -> None:
    from application.services import squareoff_service

    src = inspect.getsource(squareoff_service.SquareoffService.set_config) \
        if hasattr(squareoff_service, "SquareoffService") else inspect.getsource(squareoff_service)
    assert '.select("id")' not in src
    assert '.select("user_id").eq("user_id", user_id)' in src


def test_schema_migration_relaxes_entry_time_and_adds_created_at() -> None:
    sql = (API.parents[1] / "supabase" / "migrations"
           / "20261215_01000_user_strategies_config_columns_nullable.sql").read_text()
    assert "ALTER COLUMN entry_time DROP NOT NULL" in sql
    assert "ADD COLUMN IF NOT EXISTS created_at" in sql
    assert "DROP COLUMN" not in sql  # non-destructive by design
