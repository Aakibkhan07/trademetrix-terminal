"""Dhan login with API key + secret (DhanHQ v2 consent flow)."""
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from broker_connect import dhan_consent as dc


class _Resp:
    def __init__(self, status, data):
        self.status_code = status
        self._data = data

    def json(self):
        return self._data


class _Client:
    def __init__(self, resp):
        self.resp = resp
        self.calls = []

    async def post(self, url, params=None, headers=None):
        self.calls.append((url, params, headers))
        return self.resp


@pytest.mark.asyncio
async def test_generate_consent_returns_the_login_page():
    client = _Client(_Resp(200, {"consentAppId": "abc-123", "consentAppStatus": "GENERATED"}))
    url = await dc.generate_consent(client, "1100000001", "KEY", "SECRET")
    assert url == "https://auth.dhan.co/login/consentApp-login?consentAppId=abc-123"
    sent_url, params, headers = client.calls[0]
    assert sent_url == "https://auth.dhan.co/app/generate-consent"
    assert params == {"client_id": "1100000001"}
    assert headers == {"app_id": "KEY", "app_secret": "SECRET"}


@pytest.mark.asyncio
async def test_generate_consent_error_is_readable():
    client = _Client(_Resp(400, {"errorMessage": "Invalid app"}))
    with pytest.raises(ValueError, match="Invalid app"):
        await dc.generate_consent(client, "1100000001", "KEY", "SECRET")


@pytest.mark.asyncio
async def test_consume_consent_returns_the_token():
    client = _Client(_Resp(200, {"dhanClientId": "1100000001", "accessToken": "jwt", "expiryTime": "x"}))
    data = await dc.consume_consent(client, "tok", "KEY", "SECRET")
    assert data["accessToken"] == "jwt"
    assert client.calls[0][1] == {"tokenId": "tok"}


@pytest.mark.asyncio
async def test_exchange_stores_the_token_for_the_saved_account():
    from application.services.broker_service import BrokerService

    cred = SimpleNamespace(id="c1", encrypted_api_key="e1", encrypted_secret_key="e2",
                           additional_params={"app_id": "KEY"})
    repo = SimpleNamespace(get_by_user_and_broker_full=AsyncMock(return_value=cred),
                           update_access_token=AsyncMock())
    svc = BrokerService(repo)
    with patch.object(BrokerService, "_decrypt", side_effect=lambda v: {"e1": "1100000001", "e2": "SECRET"}[v]), \
         patch("broker_connect.dhan_consent.consume_consent",
               AsyncMock(return_value={"dhanClientId": "1100000001", "accessToken": "jwt"})), \
         patch("core.http_client.get_http_client", AsyncMock(return_value=object())):
        await svc.dhan_exchange("u1", "tok")
    repo.update_access_token.assert_awaited_once_with("c1", "jwt")


@pytest.mark.asyncio
async def test_exchange_refuses_a_different_dhan_account():
    from application.services.broker_service import BrokerService

    cred = SimpleNamespace(id="c1", encrypted_api_key="e1", encrypted_secret_key="e2",
                           additional_params={"app_id": "KEY"})
    repo = SimpleNamespace(get_by_user_and_broker_full=AsyncMock(return_value=cred),
                           update_access_token=AsyncMock())
    with patch.object(BrokerService, "_decrypt", side_effect=lambda v: {"e1": "1100000001", "e2": "SECRET"}[v]), \
         patch("broker_connect.dhan_consent.consume_consent",
               AsyncMock(return_value={"dhanClientId": "1199999999", "accessToken": "jwt"})), \
         patch("core.http_client.get_http_client", AsyncMock(return_value=object())):
        with pytest.raises(ValueError, match="different Dhan account"):
            await BrokerService(repo).dhan_exchange("u1", "tok")
    repo.update_access_token.assert_not_awaited()


def test_upstox_and_dhan_callbacks_use_the_configured_api_host():
    from infrastructure import oauth_providers as op

    with patch.object(op, "FYERS_REDIRECT_URI", "https://x.example/api/v1/brokers/fyers/callback"), \
         patch.object(op.settings, "upstox_redirect_uri", ""):
        assert op.get_redirect_uri("upstox") == "https://x.example/api/v1/brokers/upstox/callback"
