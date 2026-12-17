"""The Brokers page setup guide shows each broker's redirect URL from the metadata."""

import asyncio

import routes.v1_brokers as brokers_route


def test_metadata_carries_redirect_uri_for_login_brokers():
    metas = {m["broker"]: m for m in asyncio.run(brokers_route.list_broker_metadata())["brokers"]}
    assert metas["fyers"]["redirect_uri"].endswith("/brokers/fyers/callback")
    assert metas["zerodha"]["redirect_uri"].endswith("/brokers/zerodha/callback")
    assert "redirect_uri" not in metas["angelone"]


def test_single_broker_metadata_carries_redirect_uri():
    meta = asyncio.run(brokers_route.broker_metadata("fyers"))
    assert meta["redirect_uri"].endswith("/brokers/fyers/callback")
