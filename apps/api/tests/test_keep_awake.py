"""The feed keeper pings the service's own address so Render's free plan doesn't sleep."""

import pytest

from market import feed_keeper


def test_urls_use_render_address_and_extras(monkeypatch):
    monkeypatch.setenv("RENDER_EXTERNAL_URL", "https://api.example.com/")
    monkeypatch.setenv("KEEP_AWAKE_URLS", "https://web.example.com/, http://insecure.example.com/")
    monkeypatch.delenv("KEEP_AWAKE_ENABLED", raising=False)
    assert feed_keeper.keep_awake_urls() == [
        "https://api.example.com/health/live",
        "https://web.example.com/",
    ]


def test_urls_empty_off_render_or_when_disabled(monkeypatch):
    monkeypatch.delenv("RENDER_EXTERNAL_URL", raising=False)
    monkeypatch.delenv("KEEP_AWAKE_URLS", raising=False)
    assert feed_keeper.keep_awake_urls() == []
    monkeypatch.setenv("RENDER_EXTERNAL_URL", "https://api.example.com")
    monkeypatch.setenv("KEEP_AWAKE_ENABLED", "false")
    assert feed_keeper.keep_awake_urls() == []


@pytest.mark.asyncio
async def test_ping_counts_answers_and_survives_errors(monkeypatch):
    import httpx

    calls = []

    def handler(request):
        calls.append(str(request.url))
        if "down" in str(request.url):
            raise httpx.ConnectError("boom")
        return httpx.Response(200)

    real_client = httpx.AsyncClient

    def fake_client(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(handler)
        return real_client(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", fake_client)
    ok = await feed_keeper.ping_keep_awake(["https://up.example.com/", "https://down.example.com/"])
    assert ok == 1
    assert len(calls) == 2
