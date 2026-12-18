"""Fixes from the Dec 18 market-hours check.

- Two strategies with the same logic both bought the same option for every account.
- Strategy orders were saved without their tag, so Results showed no paper trades.
- Paper option positions showed as "EQ" with no strike or expiry.
- A reconnecting browser asked Fyers for yesterday's expired Sensex options.
"""
import datetime as _dt
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from engine.buyer_strategy_runner import AUTO_CONFIGS
from strategies.momentum_buyer import MomentumBreakoutBuyer

OWNER = "11111111-1111-1111-1111-111111111111"
U1 = "22222222-2222-2222-2222-222222222222"
SYM = "NSE:NIFTY26D2225550PE"


def _strategy(sid: str):
    cfg = dict(AUTO_CONFIGS["B1-momentum"])
    cfg["user_id"] = OWNER
    cfg["strategy_id"] = sid
    return MomentumBreakoutBuyer(cfg)


@pytest.fixture
def gate():
    with (patch("strategies.buyer_base.gate_execute_order", new_callable=AsyncMock) as g,
          patch("strategies.buyer_base.send_telegram_alert", new_callable=AsyncMock)):
        g.return_value = MagicMock(success=True, status="filled", message="")
        yield g


async def test_second_strategy_does_not_buy_the_same_option_again(gate):
    a, b = _strategy("B2-trend-rider"), _strategy("SIG-trend_rider-N-rr3")
    for s in (a, b):
        s._mirror_user_ids = AsyncMock(return_value=[U1])
    await a._place_order(SYM, "BUY", 65, "B2-trend-rider:entry")
    await b._place_order(SYM, "BUY", 65, "SIG-trend_rider-N-rr3:entry")
    assert [c.args[0] for c in gate.await_args_list] == [OWNER, U1]

    gate.reset_mock()
    await b._place_order(SYM, "SELL", 65, "SIG:exit:stop_loss")
    assert gate.await_args_list == []  # b never held it

    await a._place_order(SYM, "SELL", 65, "B2-trend-rider:exit:stop_loss")
    assert [c.args[0] for c in gate.await_args_list] == [OWNER, U1]

    gate.reset_mock()
    await b._place_order(SYM, "BUY", 65, "SIG-trend_rider-N-rr3:entry")
    assert [c.args[0] for c in gate.await_args_list] == [OWNER, U1]


async def test_strategy_tag_reaches_the_execution_request(gate):
    s = _strategy("B2-trend-rider")
    s._mirror_user_ids = AsyncMock(return_value=[])
    await s._place_order(SYM, "BUY", 65, "B2-trend-rider:entry")
    order = gate.await_args_list[0].args[1]
    assert order.reason == "B2-trend-rider:entry"

    from engine.gate import _normalized_to_execution_request
    req = _normalized_to_execution_request(OWNER, order, "paper", "strategy")
    assert req.reason == "B2-trend-rider:entry"

    from execution.manager import ExecutionManager
    built = ExecutionManager._build_normalized_order(ExecutionManager.__new__(ExecutionManager), req)
    assert built.reason == "B2-trend-rider:entry"


def test_paper_positions_show_option_fields():
    from application.services.position_service import _with_option_fields

    for sym in ("NSE:NIFTY26D2225700CE", "NIFTY26D2225700CE"):
        d = _with_option_fields({"symbol": sym, "instrument_type": "EQ"})
        assert d["instrument_type"] == "OPT"
        assert d["strike_price"] == 25700.0
        assert d["expiry_date"] == "2026-12-22"
        assert d["option_type"] == "CE"
    assert _with_option_fields({"symbol": "NSE:RELIANCE-EQ"}) == {"symbol": "NSE:RELIANCE-EQ"}


def test_expired_options_are_not_subscribed():
    from routes import v1_marketdata

    class _Day(_dt.datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 18, 11, 0, tzinfo=tz)

    with patch("datetime.datetime", _Day):
        kept = v1_marketdata._drop_expired_options(
            ["BSE:SENSEX26D1783200CE", "NSE:NIFTY26D2225700CE", "NSE:NIFTY50-INDEX", 5]
        )
    assert kept == ["NSE:NIFTY26D2225700CE", "NSE:NIFTY50-INDEX"]
