"""Paper trading on real market data (2026-12-15).

Covers what stopped paper option/futures/cash orders from trading on live prices:
- Fyers symbols: weekly vs monthly options, futures, cash -EQ (one builder).
- The trade screen's compact symbol + fields become the exchange symbol at entry.
- Fyers-form symbols resolve to Dhan contracts (otherwise every option order blocks).
- The ITM snap reads the right index spot and never a made-up one.
- Paper mark-to-market uses live prices, never a random nudge.
- LIMIT orders rest until the market reaches them, then fill.
"""
from __future__ import annotations

import asyncio
import inspect
from datetime import date

import pytest

from market import fyers_symbols as fs


# ── symbology ──────────────────────────────────────────────────────────────
@pytest.mark.parametrize("und,exp,strike,opt,expected", [
    ("NIFTY", date(2026, 12, 15), 24000, "CE", "NSE:NIFTY26D1524000CE"),      # weekly Tue
    ("NIFTY", date(2026, 12, 29), 24000, "PE", "NSE:NIFTY26DEC24000PE"),      # last Tue = monthly
    ("SENSEX", date(2026, 8, 6), 79000, "CE", "BSE:SENSEX2680679000CE"),      # repo fixture form
    ("SENSEX", date(2026, 12, 31), 85000, "PE", "BSE:SENSEX26DEC85000PE"),    # monthly Thu
    ("NIFTY", date(2026, 10, 6), 25000, "CE", "NSE:NIFTY26O0625000CE"),       # Oct = O
    ("NIFTY", date(2026, 11, 10), 25000, "CE", "NSE:NIFTY26N1025000CE"),      # Nov = N
    ("BANKNIFTY", date(2026, 12, 29), 52000.5, "CE", "NSE:BANKNIFTY26DEC52000.5CE"),
])
def test_option_symbol_forms(und, exp, strike, opt, expected) -> None:
    assert fs.option_symbol(und, exp, strike, opt) == expected


def test_monthly_detection_handles_a_holiday_shift() -> None:
    # A monthly expiry moved to Monday by a holiday is still the last one in its month.
    assert fs.is_monthly_expiry(date(2026, 12, 28))
    assert not fs.is_monthly_expiry(date(2026, 12, 22))


def test_future_and_cash_symbols() -> None:
    assert fs.future_symbol("NIFTY", date(2026, 12, 29)) == "NSE:NIFTY26DECFUT"
    assert fs.future_symbol("SENSEX", date(2026, 12, 31)) == "BSE:SENSEX26DECFUT"
    assert fs.cash_symbol("RELIANCE") == "NSE:RELIANCE-EQ"
    assert fs.cash_symbol("NSE:RELIANCE-EQ") == "NSE:RELIANCE-EQ"
    assert fs.cash_symbol("BAJAJ-AUTO") == "NSE:BAJAJ-AUTO-EQ"
    assert fs.cash_symbol("NIFTY") == "NSE:NIFTY50-INDEX"


@pytest.mark.parametrize("text,expected", [
    ("2026-12-16", date(2026, 12, 16)), ("16-12-2026", date(2026, 12, 16)),
    ("16DEC2026", date(2026, 12, 16)), ("16DEC26", date(2026, 12, 16)),
    ("16DEC", date(2026, 12, 16)), ("05JAN", date(2027, 1, 5)), ("", None), ("junk", None),
])
def test_parse_expiry(text, expected) -> None:
    assert fs.parse_expiry(text, today=date(2026, 12, 15)) == expected


def test_parse_option_symbol_round_trips() -> None:
    weekly = fs.parse_option_symbol("NSE:NIFTY26D1624000CE")
    assert weekly == {"underlying": "NIFTY", "exchange": "NSE", "expiry": date(2026, 12, 16),
                      "monthly": False, "strike": 24000.0, "option_type": "CE"}
    monthly = fs.parse_option_symbol("BSE:SENSEX26DEC85000PE")
    assert monthly["monthly"] and monthly["expiry"] == date(2026, 12, 31)
    # the UI's compact form is ambiguous and must not be guessed at
    assert fs.parse_option_symbol("NIFTY16DEC24000CE") is None
    # the old builder's output must not read as a December 2016 contract
    assert fs.parse_option_symbol("NSE:NIFTY16DEC24000CE") is None


def test_normalize_order_symbol_builds_from_the_order_fields() -> None:
    today = date(2026, 12, 15)
    # what /trade sends: compact symbol + strike/expiry/type fields
    assert fs.normalize_order_symbol("NIFTY16DEC24000CE", instrument_type="OPT", strike=24000,
                                     expiry="16DEC", option_type="CE", today=today) == "NSE:NIFTY26D1624000CE"
    assert fs.normalize_order_symbol("SENSEX31DEC85000PE", instrument_type="OPT", strike=85000,
                                     expiry="31DEC", option_type="PE", today=today) == "BSE:SENSEX26DEC85000PE"
    # an exchange symbol is left as it is
    assert fs.normalize_order_symbol("NSE:NIFTY26D1624000CE", instrument_type="OPT", strike=24000,
                                     expiry="16DEC", option_type="CE", today=today) == "NSE:NIFTY26D1624000CE"
    assert fs.normalize_order_symbol("NIFTY", instrument_type="FUT", today=today) == "NSE:NIFTY26DECFUT"
    assert fs.normalize_order_symbol("SENSEX", instrument_type="FUT", today=date(2027, 1, 30)) == "BSE:SENSEX27FEBFUT"
    assert fs.normalize_order_symbol("RELIANCE", instrument_type="EQ") == "NSE:RELIANCE-EQ"
    assert fs.normalize_order_symbol("TCS", instrument_type="EQ", exchange="BSE") == "BSE:TCS-EQ"


def test_legacy_builder_now_delegates() -> None:
    from core.constants import format_fyers_option_symbol

    assert format_fyers_option_symbol("NIFTY", 24000, "CE", date(2026, 12, 15)) == "NSE:NIFTY26D1524000CE"


def test_fyers_adapter_keeps_the_cash_series() -> None:
    from brokers.fyers_adapter import FyersAdapter

    a = FyersAdapter()
    assert a._ensure_fyers_symbol("NSE:RELIANCE-EQ") == "NSE:RELIANCE-EQ"
    assert a._ensure_fyers_symbol("RELIANCE") == "NSE:RELIANCE-EQ"
    assert a._ensure_fyers_symbol("NSE:NIFTY50-INDEX") == "NSE:NIFTY50-INDEX"
    assert a._ensure_fyers_symbol("NSE:NIFTY26D1624000CE") == "NSE:NIFTY26D1624000CE"
    assert a._ensure_fyers_symbol("NSE:NIFTY26DECFUT") == "NSE:NIFTY26DECFUT"


# ── Fyers symbols resolve to master contracts ─────────────────────────────
def test_fyers_symbols_resolve_against_the_master() -> None:
    from tests.test_dhan_instruments import loaded_provider, row

    rows = [
        row(SECURITY_ID="1", UNDERLYING_SYMBOL="NIFTY", SM_EXPIRY_DATE="2026-12-15",
            SYMBOL_NAME="NIFTY-15Dec2026-24000-CE", STRIKE_PRICE="24000", OPTION_TYPE="CE", LOT_SIZE="65"),
        row(SECURITY_ID="2", UNDERLYING_SYMBOL="NIFTY", SM_EXPIRY_DATE="2026-12-29",
            SYMBOL_NAME="NIFTY-Dec2026-24000-PE", STRIKE_PRICE="24000", OPTION_TYPE="PE", LOT_SIZE="65"),
        row(SECURITY_ID="3", UNDERLYING_SYMBOL="NIFTY", SM_EXPIRY_DATE="2026-12-22",
            SYMBOL_NAME="NIFTY-22Dec2026-24000-PE", STRIKE_PRICE="24000", OPTION_TYPE="PE", LOT_SIZE="65"),
        row(EXCH_ID="BSE", SECURITY_ID="4", UNDERLYING_SYMBOL="SENSEX", SM_EXPIRY_DATE="2026-12-31",
            SYMBOL_NAME="SENSEX-Dec2026-85000-CE", STRIKE_PRICE="85000", OPTION_TYPE="CE", LOT_SIZE="20"),
        row(INSTRUMENT="FUTIDX", SECURITY_ID="5", UNDERLYING_SYMBOL="NIFTY", SM_EXPIRY_DATE="2026-12-29",
            SYMBOL_NAME="NIFTY-Dec2026-FUT", OPTION_TYPE="", STRIKE_PRICE="", LOT_SIZE="65"),
    ]
    p = loaded_provider(rows)
    assert p.resolve("NSE:NIFTY26D1524000CE").security_id == "1"
    assert p.resolve("NSE:NIFTY26DEC24000PE").security_id == "2"   # last PE expiry in Dec
    assert p.resolve("BSE:SENSEX26DEC85000CE").lot_size == 20
    assert p.resolve("NSE:NIFTY26DECFUT").security_id == "5"
    assert p.resolve("NSE:NIFTY26D1524500CE") is None               # no such strike: blocks


# ── ITM snap ─────────────────────────────────────────────────────────────
def test_snap_uses_this_index_spot_and_never_a_constant() -> None:
    import engine.gate as gate

    src = inspect.getsource(gate._snap_to_itm_strike)
    assert "spot = 81000" not in src and "spot = 24500" not in src
    assert "INDEX_SPOT.get(" in src
    assert gate._parse_option_symbol("NIFTY16DEC24000CE") is None
    assert gate._parse_option_symbol("BSE:SENSEX26D1785000CE")[0] == "BSE:SENSEX"


@pytest.mark.asyncio
async def test_snap_without_a_live_spot_keeps_the_traders_strike(monkeypatch) -> None:
    import engine.gate as gate
    from core.models import NormalizedOrder, OptionType

    class _NoSession:
        def __init__(self, *a, **k):
            pass

        async def get_session(self):
            return None

    monkeypatch.setattr("brokers.token_manager.TokenManager", _NoSession)
    order = NormalizedOrder(symbol="BSE:SENSEX26D1785000CE", quantity=20, exchange="BSE", product="INTRADAY", side="BUY", order_type="MARKET", strike_price=85000,
                            option_type=OptionType.CE, instrument_type="OPT")
    assert await gate._snap_to_itm_strike("u-snap", order) is False
    assert order.symbol == "BSE:SENSEX26D1785000CE"


# ── paper pricing ─────────────────────────────────────────────────────────
def test_no_random_prices_on_any_paper_read_path() -> None:
    from application.services import position_service as ps
    from paper import paper_broker as pb

    import ast
    import textwrap

    for fn in (pb.PaperBroker.get_positions, ps.PositionService.get_paper_positions):
        tree = ast.parse(textwrap.dedent(inspect.getsource(fn)))
        uses_random = [n for n in ast.walk(tree)
                       if isinstance(n, ast.Name) and n.id == "random"]
        assert not uses_random, f"{fn.__qualname__} reads a random number"


@pytest.mark.asyncio
async def test_paper_position_marks_to_the_live_price(monkeypatch) -> None:
    from core.models import NormalizedOrder, OrderSide, OrderType
    from paper.paper_broker import PaperBroker

    prices = {"NSE:NIFTY26D1624000CE": 100.0}

    async def fake_ltps(symbols, *, user_id=""):
        return {s: prices[s] for s in symbols if s in prices}

    monkeypatch.setattr("market.live_quotes.live_ltps", fake_ltps)
    b = PaperBroker("u-mtm")
    b._reset_account()
    b._config.broker_delay_ms = 0
    b._config.slippage_pct = 0
    monkeypatch.setattr(b, "_persist_order", lambda *a, **k: None)
    monkeypatch.setattr(b, "_publish_event", lambda *a, **k: None)
    res = await b.place_order(NormalizedOrder(symbol="NSE:NIFTY26D1624000CE", side=OrderSide.BUY, exchange="NFO", product="INTRADAY",
                                              order_type=OrderType.MARKET, quantity=65))
    assert res.status == "filled" and res.avg_price == pytest.approx(100.0)

    prices["NSE:NIFTY26D1624000CE"] = 112.5
    first = await b.get_positions()
    second = await b.get_positions()
    # the same price on every read, not a fresh random nudge each time
    assert first[0].unrealised_pnl == second[0].unrealised_pnl == pytest.approx(65 * 12.5)
    assert b._positions["NSE:NIFTY26D1624000CE"].last_price == 112.5


@pytest.mark.asyncio
async def test_limit_order_rests_then_fills_when_the_market_reaches_it(monkeypatch) -> None:
    from core.models import NormalizedOrder, OrderSide, OrderType
    from market.cache import market_cache
    from paper.paper_broker import PaperBroker

    sym = "BSE:SENSEX26D1785000PE"
    prices = {sym: 120.0}

    async def fake_ltps(symbols, *, user_id=""):
        for s in symbols:
            if s in prices:
                market_cache.put_quote(s, {"last_price": prices[s], "ltp": prices[s]})
        return {s: prices[s] for s in symbols if s in prices}

    monkeypatch.setattr("market.live_quotes.live_ltps", fake_ltps)
    b = PaperBroker("u-limit")
    b._reset_account()
    b._config.broker_delay_ms = 0
    b._config.slippage_pct = 0
    monkeypatch.setattr(b, "_persist_order", lambda *a, **k: None)
    monkeypatch.setattr(b, "_publish_event", lambda *a, **k: None)
    res = await b.place_order(NormalizedOrder(symbol=sym, side=OrderSide.BUY, order_type=OrderType.LIMIT, exchange="BSE", product="INTRADAY",
                                              price=100.0, quantity=20))
    assert res.status == "pending"   # 120 > 100: must not fill at 120
    assert not await b.get_positions()

    prices[sym] = 98.0
    positions = await b.get_positions()
    assert len(positions) == 1 and positions[0].quantity == 20
    assert positions[0].average_buy_price == pytest.approx(98.0)


@pytest.mark.asyncio
async def test_live_ltps_falls_back_to_the_cache_only_for_real_prices(monkeypatch) -> None:
    from market import live_quotes
    from market.cache import market_cache

    async def none(*a, **k):
        return None

    monkeypatch.setattr(live_quotes, "_user_fyers_session", none)
    monkeypatch.setattr(live_quotes, "_shared_fyers_session", none)
    market_cache.put_quote("NSE:RELIANCE-EQ", {"last_price": 1500.0})
    got = await live_quotes.live_ltps(["NSE:RELIANCE-EQ", "NSE:NOPRICE-EQ"])
    assert got == {"NSE:RELIANCE-EQ": 1500.0}


def test_engine_trade_entry_normalises_the_symbol() -> None:
    from application.services.engine_service import EngineService

    src = inspect.getsource(EngineService.execute_trade)
    assert "normalize_order_symbol(" in src
    assert '"BSE" if exchange_for(' in src


def test_option_chain_honours_the_chosen_expiry() -> None:
    from market.option_chain import OptionChainEngine

    src = inspect.getsource(OptionChainEngine._fetch_fyers_option_chain)
    assert '"timestamp": str(e["expiry"])' in src
    assert inspect.signature(OptionChainEngine._fetch_fyers_option_chain).parameters.get("expiry")


if __name__ == "__main__":  # pragma: no cover
    asyncio.run(test_snap_without_a_live_spot_keeps_the_traders_strike(None))


def test_itm_snap_is_off_unless_configured(monkeypatch) -> None:
    """The trader's strike is traded unless ITM_STRIKE_SNAP is switched on."""
    import engine.gate as gate
    from core.config import settings

    assert settings.itm_strike_snap is False
    src = inspect.getsource(gate.execute_order)
    assert 'getattr(settings, "itm_strike_snap", False)' in src
