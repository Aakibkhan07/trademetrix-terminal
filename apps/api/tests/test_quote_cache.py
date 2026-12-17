from core.models import Exchange, Quote, Tick
from market import quote_cache


def _quote(price=100.0):
    return Quote(symbol="NSE:NIFTY50-INDEX", exchange=Exchange.NSE, last_price=price,
                 open=99.0, high=101.0, low=98.0, close=97.0)


def _tick(price):
    return Tick(symbol="NSE:NIFTY50-INDEX", exchange=Exchange.NSE, last_price=price)


def setup_function():
    quote_cache.clear()


def test_miss_when_nothing_cached():
    assert quote_cache.cached_quote("NSE:NIFTY50-INDEX", None, None, now=0) is None


def test_fresh_quote_returned_as_is():
    quote_cache.remember([_quote()], now=1000)
    q = quote_cache.cached_quote("NSE:NIFTY50-INDEX", None, None, now=1002)
    assert q is not None and q.last_price == 100.0


def test_older_quote_takes_price_from_fresh_tick():
    quote_cache.remember([_quote()], now=1000)
    q = quote_cache.cached_quote("NSE:NIFTY50-INDEX", _tick(102.5), 1.0, now=1030)
    assert q is not None
    assert q.last_price == 102.5
    assert q.high == 102.5  # new high carried
    assert q.close == 97.0  # previous close stays from the broker


def test_older_quote_without_fresh_tick_is_a_miss():
    quote_cache.remember([_quote()], now=1000)
    assert quote_cache.cached_quote("NSE:NIFTY50-INDEX", _tick(102.5), 30.0, now=1030) is None
    assert quote_cache.cached_quote("NSE:NIFTY50-INDEX", None, None, now=1030) is None


def test_quote_past_base_age_is_a_miss_even_with_tick():
    quote_cache.remember([_quote()], now=1000)
    assert quote_cache.cached_quote("NSE:NIFTY50-INDEX", _tick(102.5), 1.0, now=1061) is None


def test_zero_price_quotes_not_remembered():
    quote_cache.remember([_quote(0.0)], now=1000)
    assert quote_cache.cached_quote("NSE:NIFTY50-INDEX", None, None, now=1000) is None
