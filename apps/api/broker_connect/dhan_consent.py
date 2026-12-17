"""Dhan login with an API key and secret (DhanHQ v2 consent flow).

Dhan does not use a standard OAuth code exchange. An individual trader creates an API key
and secret on web.dhan.co and sets a redirect URL there. A login then takes three steps:

1. ``POST https://auth.dhan.co/app/generate-consent?client_id=<Dhan client id>`` with the
   ``app_id`` (API key) and ``app_secret`` headers returns a ``consentAppId``.
2. The user opens ``https://auth.dhan.co/login/consentApp-login?consentAppId=<id>`` and logs
   in; Dhan sends the browser to the redirect URL with ``?tokenId=<id>``.
3. ``POST https://auth.dhan.co/app/consumeApp-consent?tokenId=<id>`` with the same headers
   returns ``accessToken`` (and ``expiryTime``).

The redirect lands on the web app's Brokers page, which is signed in, so the page hands the
``tokenId`` to ``POST /brokers/dhan/exchange``: no OAuth ``state`` is needed to know whose
login it is.

The old provider called ``api.dhan.co/v2/oauth/authorize`` and ``/oauth/token``, which are
not part of Dhan's API, so a Dhan login could never complete.
"""
from __future__ import annotations

from typing import Any

AUTH_BASE = "https://auth.dhan.co"


def consent_login_url(consent_app_id: str) -> str:
    return f"{AUTH_BASE}/login/consentApp-login?consentAppId={consent_app_id}"


def _headers(app_id: str, app_secret: str) -> dict[str, str]:
    return {"app_id": app_id, "app_secret": app_secret}


def _error(data: Any, status: int) -> str:
    if isinstance(data, dict):
        for key in ("errorMessage", "message", "error_description", "error", "remarks"):
            if data.get(key):
                return str(data[key])
    return f"HTTP {status}"


async def generate_consent(client, dhan_client_id: str, app_id: str, app_secret: str) -> str:
    """Start a login; returns the URL the user opens to log in to Dhan."""
    resp = await client.post(
        f"{AUTH_BASE}/app/generate-consent",
        params={"client_id": dhan_client_id},
        headers=_headers(app_id, app_secret),
    )
    try:
        data = resp.json()
    except Exception:  # noqa: BLE001
        data = {}
    consent_id = data.get("consentAppId") if isinstance(data, dict) else None
    if resp.status_code != 200 or not consent_id:
        raise ValueError(f"Dhan did not start the login: {_error(data, resp.status_code)}")
    return consent_login_url(str(consent_id))


async def consume_consent(client, token_id: str, app_id: str, app_secret: str) -> dict[str, Any]:
    """Finish a login; returns Dhan's answer with ``accessToken`` and ``expiryTime``."""
    resp = await client.post(
        f"{AUTH_BASE}/app/consumeApp-consent",
        params={"tokenId": token_id},
        headers=_headers(app_id, app_secret),
    )
    try:
        data = resp.json()
    except Exception:  # noqa: BLE001
        data = {}
    if resp.status_code != 200 or not isinstance(data, dict) or not data.get("accessToken"):
        raise ValueError(f"Dhan login failed: {_error(data, resp.status_code)}")
    return data
