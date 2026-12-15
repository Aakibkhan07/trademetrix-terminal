"""Strategy paper deploy on real contracts (Dec 2026 demo test).

Deploying a builder strategy to paper failed for every index with "no authoritative
lot size", and behind that it struck SENSEX around a made-up 24000 spot, priced every
strike at 1.0 and built order symbols no quote feed recognises. These tests pin the
fixes: lot and expiry come from the listed Dhan contracts, the order symbol is the
exchange (Fyers) symbol, and the spot is real or the deploy says why it cannot run.
"""
from __future__ import annotations

from datetime import date, timedelta
from types import SimpleNamespace

import pytest

from core.models import (
    Exchange, LegExpiry, LegOptionType, LegPosition, LegSegment, StrikeCriteria,
    UserStrategy, UserStrategyLeg,
)
from market import instruments
from market.dhan_instruments import INDEX_OPTION, INDEX_FUTURE, dhan_instrument_provider
from market.instruments import instrument_resolver, resolve_lot_size


def _row(family, lot, expiry):
    return SimpleNamespace(instrument_family=family, lot_size=lot, expiry_date=expiry.isoformat())


class _FakeDataset:
    def __init__(self, rows_by_underlying):
        self._rows = rows_by_underlying

    def rows_for_underlying(self, name):
        return self._rows.get(name.upper(), [])


@pytest.fixture
def master(monkeypatch):
    """A loaded master with SENSEX and NIFTY options, plus no other resolver."""
    today = date.today()
    rows = {
        "SENSEX": [
            _row(INDEX_OPTION, 20, today - timedelta(days=3)),   # expired series, old lot
            _row(INDEX_OPTION, 20, today + timedelta(days=2)),
            _row(INDEX_OPTION, 20, today + timedelta(days=9)),
        ],
        "NIFTY": [
            _row(INDEX_OPTION, 75, today + timedelta(days=40)),  # far series, new lot
            _row(INDEX_OPTION, 65, today + timedelta(days=1)),   # nearest series
            _row(INDEX_FUTURE, 65, today + timedelta(days=20)),
        ],
    }
    monkeypatch.setattr(dhan_instrument_provider, "_dataset", _FakeDataset(rows))
    saved = list(instrument_resolver._providers)
    instrument_resolver._providers = []
    yield rows
    instrument_resolver._providers = saved


# ── lot size ──

def test_bare_index_lot_comes_from_nearest_listed_option(master):
    assert resolve_lot_size("SENSEX") == 20
    # NIFTY lists two lots; the next contract to trade decides, not the smallest.
    assert resolve_lot_size("NIFTY") == 65


def test_index_lot_accepts_spot_style_names(master):
    assert resolve_lot_size("BSE:SENSEX-INDEX") == 20
    assert resolve_lot_size("NSE:NIFTY50-INDEX") == 65


def test_unknown_or_unloaded_index_stays_unresolved(master, monkeypatch):
    assert resolve_lot_size("FINNIFTY") is None
    assert resolve_lot_size("NIFTY24000CE") is None  # not a bare name
    monkeypatch.setattr(dhan_instrument_provider, "_dataset", None)
    assert resolve_lot_size("NIFTY") is None


def test_stock_instrument_type_does_not_use_index_lot(master):
    assert resolve_lot_size("NIFTY", instrument_type="EQ") is None


# ── compiler ──

def _strategy(index, *legs):
    return UserStrategy(
        id="s1", user_id="u1", name="t", index_symbol=index, strategy_type="intraday",
        entry_time="09:20", exit_time="15:15", legs=list(legs),
    )


def _leg(order=1, *, opt=LegOptionType.ce, seg=LegSegment.options, crit=StrikeCriteria.atm_offset,
         val=0.0, expiry=LegExpiry.weekly):
    return UserStrategyLeg(
        leg_order=order, segment=seg, position=LegPosition.sell, option_type=opt if seg == LegSegment.options else None,
        lots=1, expiry=expiry, strike_criteria=crit, strike_value=val,
    )


def _strikes_only(spot, interval):
    atm = round(spot / interval) * interval
    return {"strikes": [{"strike": atm + i * interval, "CE": {}, "PE": {}} for i in range(-5, 6)]}


def test_sensex_leg_is_a_bse_contract_on_the_listed_expiry(master):
    from engine.strategy_compiler import compile_user_strategy
    plan = compile_user_strategy(_strategy("SENSEX", _leg()), spot_price=85030.0,
                                 option_chain=_strikes_only(85030.0, 100))
    order = plan.orders[0]
    nearest = date.today() + timedelta(days=2)
    assert order.exchange == Exchange.BSE
    assert order.symbol.startswith("BSE:SENSEX")
    assert order.symbol.endswith("85000CE")
    assert order.quantity == 20
    assert order.expiry_date == nearest.strftime("%d%b%Y").upper()


def test_nifty_leg_is_an_nse_contract(master):
    from engine.strategy_compiler import compile_user_strategy
    plan = compile_user_strategy(_strategy("NIFTY", _leg(opt=LegOptionType.pe)), spot_price=25980.0,
                                 option_chain=_strikes_only(25980.0, 50))
    order = plan.orders[0]
    assert order.exchange == Exchange.NFO
    assert order.symbol.startswith("NSE:NIFTY")
    assert order.symbol.endswith("26000PE")


def test_next_weekly_uses_the_second_listed_expiry(master):
    from engine.strategy_compiler import resolve_expiry_date
    leg = _leg(expiry=LegExpiry.next_weekly)
    assert resolve_expiry_date(leg, "SENSEX") == date.today() + timedelta(days=9)


def test_premium_rule_without_prices_refuses_instead_of_guessing(master):
    from engine.strategy_compiler import compile_user_strategy
    s = _strategy("NIFTY", _leg(crit=StrikeCriteria.premium_closest, val=100.0))
    with pytest.raises(ValueError, match="live option prices"):
        compile_user_strategy(s, spot_price=25980.0, option_chain=_strikes_only(25980.0, 50))


def test_unquoted_strikes_are_not_treated_as_free(master):
    """A strike with no quote must not win a premium rule as if it cost 0."""
    from engine.strategy_compiler import compile_user_strategy
    chain = {"strikes": [
        {"strike": 25900, "CE": {}, "PE": {}},
        {"strike": 26000, "CE": {"ltp": 120.0}, "PE": {"ltp": 90.0}},
        {"strike": 26100, "CE": {"ltp": 70.0}, "PE": {"ltp": 150.0}},
    ]}
    s = _strategy("NIFTY", _leg(crit=StrikeCriteria.premium_closest, val=5.0))
    plan = compile_user_strategy(s, spot_price=25980.0, option_chain=chain)
    assert plan.orders[0].strike_price == 26100


# ── market data for deploy ──

@pytest.mark.asyncio
async def test_deploy_market_data_refuses_without_a_real_spot(monkeypatch):
    from application.services import strategy_service
    import market.live_quotes as lq
    from market.historical import historical_engine

    async def no_prices(symbols, user_id=""):
        return {}

    async def no_candles(**kwargs):
        return []

    monkeypatch.setattr(lq, "live_ltps", no_prices)
    monkeypatch.setattr(historical_engine, "get_historical", no_candles)
    with pytest.raises(ValueError, match="Connect Fyers"):
        await strategy_service._resolve_market_data("SENSEX", "u1")


@pytest.mark.asyncio
async def test_deploy_market_data_uses_live_spot_and_real_chain(monkeypatch):
    from application.services import strategy_service
    import market.live_quotes as lq
    from market.option_chain import option_chain_engine

    async def prices(symbols, user_id=""):
        return {"BSE:SENSEX-INDEX": 85030.0}

    async def chain(symbol, expiry=""):
        return {"optionChain": [
            {"strike": 85000, "call": {"ltp": 310.5}, "put": {"ltp": 0}},
        ]}

    monkeypatch.setattr(lq, "live_ltps", prices)
    monkeypatch.setattr(option_chain_engine, "get_option_chain", chain)
    spot, data = await strategy_service._resolve_market_data("SENSEX", "u1")
    assert spot == 85030.0
    assert data == {"strikes": [{"strike": 85000.0, "CE": {"ltp": 310.5}, "PE": {}}], "expiry": ""}


@pytest.mark.asyncio
async def test_deploy_market_data_falls_back_to_strikes_only(monkeypatch):
    from application.services import strategy_service
    import market.live_quotes as lq
    from market.option_chain import option_chain_engine

    async def prices(symbols, user_id=""):
        return {"BSE:SENSEX-INDEX": 85030.0}

    async def empty_chain(symbol, expiry=""):
        return {}

    monkeypatch.setattr(lq, "live_ltps", prices)
    monkeypatch.setattr(option_chain_engine, "get_option_chain", empty_chain)
    spot, data = await strategy_service._resolve_market_data("SENSEX", "u1")
    strikes = [s["strike"] for s in data["strikes"]]
    assert 85000 in strikes
    assert all(s["CE"] == {} and s["PE"] == {} for s in data["strikes"])
    assert 24000 not in strikes


# ── per-leg contract (Codex review on PR 8) ──

def test_price_rule_on_another_expiry_refuses(master):
    from engine.strategy_compiler import compile_user_strategy
    near = (date.today() + timedelta(days=2)).strftime("%d%b").upper()
    chain = {"strikes": [{"strike": 85000.0, "CE": {"ltp": 300.0}, "PE": {"ltp": 280.0}}], "expiry": near}
    s = _strategy("SENSEX", _leg(crit=StrikeCriteria.premium_closest, val=300.0, expiry=LegExpiry.next_weekly))
    with pytest.raises(ValueError, match="expiry"):
        compile_user_strategy(s, spot_price=85030.0, option_chain=chain)
    # Same expiry as the chain: allowed.
    s2 = _strategy("SENSEX", _leg(crit=StrikeCriteria.premium_closest, val=300.0))
    plan = compile_user_strategy(s2, spot_price=85030.0, option_chain=chain)
    assert plan.orders[0].strike_price == 85000.0


def test_each_leg_is_sized_from_its_own_contract(master, monkeypatch):
    import market.instruments as mi
    from engine.strategy_compiler import compile_user_strategy
    far = date.today() + timedelta(days=9)

    def fake_option(underlying, *, expiry, strike, option_type, broker="dhan"):
        lot = 30 if expiry == far.isoformat() else 20
        return mi.Instrument(broker="dhan", security_id="1", broker_symbol="x",
                             exchange_segment="BSE_FNO", instrument_type="OPT", lot_size=lot, source="t")

    monkeypatch.setattr(mi, "resolve_option_contract", fake_option)
    s = _strategy("SENSEX", _leg(1), _leg(2, opt=LegOptionType.pe, expiry=LegExpiry.next_weekly))
    plan = compile_user_strategy(s, spot_price=85030.0, option_chain=_strikes_only(85030.0, 100))
    assert [o.quantity for o in plan.orders] == [20, 30]


def test_strategy_orders_carry_the_user_strategy_key(master):
    from engine.strategy_compiler import compile_user_strategy
    plan = compile_user_strategy(_strategy("NIFTY", _leg()), spot_price=25980.0,
                                 option_chain=_strikes_only(25980.0, 50))
    assert plan.orders[0].user_strategy_id == "s1"
