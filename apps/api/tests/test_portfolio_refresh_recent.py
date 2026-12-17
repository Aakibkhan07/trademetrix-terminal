import asyncio

import pytest

from portfolio.manager import PortfolioManager


@pytest.fixture
def manager(monkeypatch):
    pm = PortfolioManager()
    calls = {"n": 0}

    async def fake_refresh(user_id, broker):
        calls["n"] += 1
        await asyncio.sleep(0.05)
        key = f"{user_id}:{broker}"
        pm._states[key] = object()
        pm._refreshed_at[key] = __import__("time").monotonic()
        return pm._states[key]

    monkeypatch.setattr(pm, "refresh", fake_refresh)
    pm._states.pop("u1:paper", None)
    pm._refreshed_at.pop("u1:paper", None)
    pm._refreshing.pop("u1:paper", None)
    return pm, calls


async def test_concurrent_reads_share_one_refresh(manager):
    pm, calls = manager
    a, b, c = await asyncio.gather(*(pm.refresh_recent("u1", "paper") for _ in range(3)))
    assert calls["n"] == 1
    assert a is b is c


async def test_recent_refresh_is_reused(manager):
    pm, calls = manager
    await pm.refresh_recent("u1", "paper")
    await pm.refresh_recent("u1", "paper")
    assert calls["n"] == 1


async def test_old_refresh_is_redone(manager):
    pm, calls = manager
    await pm.refresh_recent("u1", "paper")
    pm._refreshed_at["u1:paper"] -= 10
    await pm.refresh_recent("u1", "paper")
    assert calls["n"] == 2
