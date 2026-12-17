"""Strategy orders are paper-only and are copied to assigned users.

The auto-started option-buying strategies ran with backtest_mode on, so their
trades never reached any account. They now place real paper orders, copy each
entry to users the strategy is assigned to, and close exactly those copies.
"""
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from engine.buyer_strategy_runner import AUTO_CONFIGS, PLAN_STRATEGY_ORDER
from strategies.momentum_buyer import MomentumBreakoutBuyer

OWNER = "11111111-1111-1111-1111-111111111111"
U1 = "22222222-2222-2222-2222-222222222222"
U2 = "33333333-3333-3333-3333-333333333333"


def _strategy(**over):
    cfg = dict(AUTO_CONFIGS["B1-momentum"])
    cfg["user_id"] = OWNER
    cfg.update(over)
    return MomentumBreakoutBuyer(cfg)


@pytest.fixture
def gate():
    with (patch("strategies.buyer_base.gate_execute_order", new_callable=AsyncMock) as g,
          patch("strategies.buyer_base.send_telegram_alert", new_callable=AsyncMock)):
        g.return_value = MagicMock(success=True, status="filled", message="")
        yield g


def test_auto_configs_trade_in_paper_not_backtest():
    assert AUTO_CONFIGS, "no built-in strategies"
    for sid, cfg in AUTO_CONFIGS.items():
        assert cfg["backtest_mode"] is False, sid
        assert cfg["strategy_id"] == sid
        assert 2.0 <= cfg["rr_target"] <= 5.0, sid
    assert {c["index"] for c in AUTO_CONFIGS.values()} == {"NIFTY", "SENSEX"}
    assert set(PLAN_STRATEGY_ORDER) == set(AUTO_CONFIGS)


def test_rr_is_deterministic_and_inside_band():
    assert _strategy(rr_target=1.5)._get_rr() == 2.0
    assert _strategy(rr_target=3.5)._get_rr() == 3.5
    assert _strategy(rr_target=9.0)._get_rr() == 5.0
    s = _strategy(rr_target=2.7)
    assert {s._get_rr() for _ in range(20)} == {2.7}


async def test_orders_are_always_paper_and_copied_to_assigned_users(gate):
    s = _strategy()
    s._mirror_user_ids = AsyncMock(return_value=[U1, U2])
    await s._place_order("NSE:NIFTY26DEC25900CE", "BUY", 65, "B1-momentum:entry", premium=100.0)

    users = [c.args[0] for c in gate.await_args_list]
    assert users == [OWNER, U1, U2]
    for call in gate.await_args_list:
        order = call.args[1]
        assert order.is_paper is True
        assert order.user_id == call.args[0]
        assert order.quantity == 65
    assert len({c.args[1].client_order_id for c in gate.await_args_list}) == 3
    assert s._mirror_book == {"NSE:NIFTY26DEC25900CE": [U1, U2]}


async def test_exit_closes_only_the_users_who_took_the_entry(gate):
    s = _strategy()
    s._mirror_user_ids = AsyncMock(return_value=[U1])
    await s._place_order("NSE:NIFTY26DEC25900CE", "BUY", 65, "entry")
    # U2 is assigned after the entry: the exit must not sell for U2.
    s._mirror_user_ids = AsyncMock(return_value=[U1, U2])
    gate.reset_mock()
    await s._place_order("NSE:NIFTY26DEC25900CE", "SELL", 65, "exit:target")
    assert [c.args[0] for c in gate.await_args_list] == [OWNER, U1]
    s._mirror_user_ids.assert_not_awaited()
    assert s._mirror_book == {}


async def test_failed_copy_is_not_booked_for_exit(gate):
    async def fake(uid, order, source="strategy"):
        return MagicMock(success=uid != U2, status="filled", message="RISK_CHECK_FAILED")

    gate.side_effect = fake
    s = _strategy()
    s._mirror_user_ids = AsyncMock(return_value=[U1, U2])
    await s._place_order("NSE:NIFTY26DEC25900CE", "BUY", 65, "entry")
    assert s._mirror_book == {"NSE:NIFTY26DEC25900CE": [U1]}


async def test_sensex_options_go_to_bse(gate):
    s = _strategy(index="SENSEX")
    s._mirror_user_ids = AsyncMock(return_value=[])
    await s._place_order("BSE:SENSEX26D1784800PE", "BUY", 20, "entry")
    assert gate.await_args_list[0].args[1].exchange.value == "BSE"


def test_mirror_book_survives_a_restart():
    s = _strategy()
    s._mirror_book = {"NSE:NIFTY26DEC25900CE": [U1]}
    state = s.to_state()
    t = _strategy()
    t.from_state(state)
    assert t._mirror_book == {"NSE:NIFTY26DEC25900CE": [U1]}


async def test_backtest_mode_places_no_orders(gate):
    s = _strategy(backtest_mode=True)
    s._mirror_user_ids = AsyncMock(return_value=[U1])
    await s._place_order("NSE:NIFTY26DEC25900CE", "BUY", 65, "entry", premium=100.0)
    gate.assert_not_awaited()


async def test_mirror_lookup_reads_active_assignments():
    s = _strategy()
    table = MagicMock()
    chain = table.select.return_value.eq.return_value.eq.return_value.eq.return_value
    chain.execute.return_value = MagicMock(data=[{"user_id": U1}, {"user_id": OWNER}, {"user_id": U1}, {"user_id": U2}])
    client = MagicMock()
    client.table.return_value = table
    with patch("core.db.get_supabase", return_value=client):
        users = await s._mirror_user_ids()
    client.table.assert_called_with("strategy_assignments")
    table.select.return_value.eq.assert_called_with("strategy_key", "B1-momentum")
    assert users == [U1, U2]


def test_backtest_uses_the_live_settings():
    from application.services.buyer_strategy_service import live_settings_for

    hz = live_settings_for("hero_zero", "sensex")
    assert hz["sl_pct"] == 40.0 and hz["rr_target"] == 3.5
    assert "strategy_id" not in hz and "backtest_mode" not in hz
    assert live_settings_for("trend_rider_buyer", "NIFTY")["sl_pct"] == 10.0
    assert live_settings_for("no_such", "NIFTY") == {}


def test_hero_zero_can_size_at_least_one_lot():
    """A typical expiry-day NIFTY premium of 30 with a 40% stop must fit the risk budget."""
    from strategies.hero_zero import HeroZero

    cfg = dict(AUTO_CONFIGS["HZ-nifty"])
    hz = HeroZero(cfg)
    lots, qty, _ = hz._premium_size(30.0, 30.0 * 0.6, 65)
    assert lots >= 1 and qty >= 65


async def test_order_carries_the_config_id_in_reason_not_the_uuid_column(gate):
    """orders.strategy_id is a UUID column; a config id there made every insert fail."""
    s = _strategy()
    s._mirror_user_ids = AsyncMock(return_value=[])
    await s._place_order("BSE:SENSEX26D1783000CE", "BUY", 20, "B1-momentum:entry", premium=196.7)
    order = gate.await_args_list[0].args[1]
    assert order.strategy_id is None
    assert order.reason == "B1-momentum:entry"


async def test_exit_without_a_filled_entry_is_not_sent(gate):
    """A lost or failed entry must not turn the exit into a naked short."""
    s = _strategy()
    s._mirror_user_ids = AsyncMock(return_value=[])
    await s._place_order("NSE:NIFTY26DEC25900CE", "SELL", 65, "B1-momentum:exit", premium=120.0)
    assert gate.await_count == 0

    await s._place_order("NSE:NIFTY26DEC25900CE", "BUY", 65, "B1-momentum:entry", premium=100.0)
    await s._place_order("NSE:NIFTY26DEC25900CE", "SELL", 65, "B1-momentum:exit", premium=120.0)
    assert [c.args[1].side.value for c in gate.await_args_list] == ["BUY", "SELL"]
    assert s._owner_open == []


def test_owner_open_survives_a_restart():
    s = _strategy()
    s._owner_open = ["NSE:NIFTY26DEC25900CE"]
    t = _strategy()
    t.from_state(s.to_state())
    assert t._owner_open == ["NSE:NIFTY26DEC25900CE"]
