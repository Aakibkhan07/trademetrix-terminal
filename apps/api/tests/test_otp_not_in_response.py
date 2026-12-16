"""A login code is never returned in an API response unless a developer asked for it.

When email delivery failed, /auth/send-otp answered with the code itself, so anyone could sign
in to any account (an admin's included) by requesting a code for its email.
"""
from __future__ import annotations

import pytest

import core.config as config


@pytest.fixture
def no_delivery(monkeypatch):
    import routes.v1_auth as auth

    async def _never(*a, **k):
        return False

    async def _allow(*a, **k):
        return True, ""

    async def _noop(*a, **k):
        return None

    monkeypatch.setattr(auth, "_send_otp_email", _never)
    monkeypatch.setattr(auth, "_rate_limit_otp_send", _allow)
    monkeypatch.setattr(auth, "_store_otp_code", _noop)
    monkeypatch.setattr(auth, "_record_otp_send", _noop)

    class _Q:
        def __getattr__(self, name):
            return lambda *a, **k: self

        def execute(self):
            return type("R", (), {"data": []})()

    monkeypatch.setattr(auth, "get_supabase", lambda: type("S", (), {"table": lambda self, n: _Q()})())
    return auth


@pytest.mark.asyncio
async def test_send_otp_hides_the_code_by_default(no_delivery, monkeypatch):
    monkeypatch.setattr(config.settings, "expose_dev_otp", False)
    req = no_delivery.SendOTPRequest(email="someone@example.com")
    out = await no_delivery.send_otp(req)
    assert out.get("dev_otp") is None
    assert out["delivered"] is False


@pytest.mark.asyncio
async def test_send_otp_hides_the_code_in_production_even_when_asked(no_delivery, monkeypatch):
    monkeypatch.setattr(config.settings, "expose_dev_otp", True)
    monkeypatch.setattr(config.settings, "env", "production")
    out = await no_delivery.send_otp(no_delivery.SendOTPRequest(email="someone@example.com"))
    assert out.get("dev_otp") is None


def test_dev_otp_only_on_explicit_dev_setting(monkeypatch):
    monkeypatch.setattr(config.settings, "env", "development")
    monkeypatch.setattr(config.settings, "expose_dev_otp", False)
    assert config.dev_otp_allowed() is False
    monkeypatch.setattr(config.settings, "expose_dev_otp", True)
    assert config.dev_otp_allowed() is True
    monkeypatch.setattr(config.settings, "env", "production")
    assert config.dev_otp_allowed() is False


def test_otp_router_never_puts_the_code_in_its_message():
    from pathlib import Path

    src = Path("routes/v1_otp.py").read_text()
    assert "dev code: {code}" not in src
