"""Fyers history candles carry IST-aware timestamps (and the right exchange)."""

from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock

import pytest

from brokers.fyers_adapter import FyersAdapter
from core.models import Exchange

# 2026-12-16 09:15 IST == 03:45 UTC
OPEN_TS = int(datetime(2026, 12, 16, 3, 45, tzinfo=UTC).timestamp())


def _adapter(candles):
    a = FyersAdapter()
    resp = MagicMock(status_code=200)
    a._http = MagicMock()
    a._http.request = AsyncMock(return_value=resp)
    a._safe_json = MagicMock(return_value={"candles": candles})
    return a


@pytest.mark.asyncio
async def test_history_timestamp_is_ist_aware() -> None:
    a = _adapter([[OPEN_TS, 100, 101, 99, 100.5, 1000]])
    out = await a.get_historical("NSE:NIFTY50-INDEX", "5", "1", "2")
    ts = out[0].timestamp
    assert ts.utcoffset() == timedelta(hours=5, minutes=30)
    assert (ts.hour, ts.minute) == (9, 15)
    assert ts.isoformat().startswith("2026-12-16T09:15:00")
    assert out[0].exchange == Exchange.NSE


@pytest.mark.asyncio
async def test_sensex_history_is_bse() -> None:
    a = _adapter([[OPEN_TS, 100, 101, 99, 100.5, 1000]])
    out = await a.get_historical("BSE:SENSEX-INDEX", "5", "1", "2")
    assert out[0].exchange == Exchange.BSE


def test_parse_instrument_reads_q4_weekly_options() -> None:
    from core.models import InstrumentType, OptionType

    out = FyersAdapter._parse_instrument("BSE:SENSEX26D1784800CE")
    assert out["instrument_type"] == InstrumentType.OPT
    assert out["strike_price"] == 84800.0
    assert out["expiry_date"] == "2026-12-17"
    assert out["option_type"] == OptionType.CE


def test_parse_instrument_still_reads_monthly_and_futures() -> None:
    from core.models import InstrumentType

    assert FyersAdapter._parse_instrument("NSE:NIFTY26DEC26000PE")["instrument_type"] == InstrumentType.OPT
    assert FyersAdapter._parse_instrument("NSE:NIFTY26DECFUT")["instrument_type"] == InstrumentType.FUT
    assert FyersAdapter._parse_instrument("NSE:SBIN-EQ")["instrument_type"] == InstrumentType.EQ


@pytest.mark.asyncio
async def test_history_is_a_get_with_query_params() -> None:
    a = _adapter([[OPEN_TS, 100, 101, 99, 100.5, 1000]])
    await a.get_historical("NSE:NIFTY50-INDEX", "5", "1", "2")
    call = a._http.request.await_args
    assert call.args[0] == "GET"
    assert call.args[1].endswith("/data/history")
    p = call.kwargs["params"]
    assert p["symbol"] == "NSE:NIFTY50-INDEX" and p["resolution"] == "5" and p["cont_flag"] == "1"
    assert "json_body" not in call.kwargs
