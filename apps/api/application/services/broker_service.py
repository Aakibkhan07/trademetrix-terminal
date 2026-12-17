import logging
import re
import secrets

from application.interfaces.broker_oauth import EXECUTION, BrokerRepository
from core.cache import cache
from domain.broker import BrokerOAuthConfig, BrokerCredential
from infrastructure.oauth_providers import get_oauth_provider, get_redirect_uri

logger = logging.getLogger(__name__)

STATE_TTL = 600


class BrokerService:
    def __init__(self, repo: BrokerRepository):
        self._repo = repo

    async def list_credentials(self, user_id: str) -> list[dict]:
        return await self._repo.list_credentials(user_id)

    async def resolve_market_data_broker(self, user_id: str) -> str | None:
        """The broker whose prices should be shown to this tenant.

        Lives here rather than on `EngineService` because the resolution belongs to the
        credential, and `BrokerService` is the layer that owns credentials — it already
        holds the repository. `EngineService` has no repository and does its own Supabase
        reads, so reaching across for this would either duplicate the fallback rule in two
        places or drag infrastructure into a service that currently does not know about it.

        Delegates so there is exactly one implementation of the rule: the tenant's active
        market-data credential, else their execution broker. That fallback is what makes
        the separation safe to roll out — a tenant with no market-data credential resolves
        to what they resolved to before, rather than to "no prices".
        """
        return await self._repo.resolve_market_data_broker(user_id)

    async def save_credentials(self, user_id: str, broker: str, api_key: str, secret_key: str, access_token: str | None = None, additional_params: dict | None = None, *, role: str = EXECUTION) -> BrokerCredential:
        if not self._broker_supported(broker):
            raise ValueError(f"Unsupported broker: {broker}")
        self._validate_identifier(broker, api_key)
        return await self._repo.upsert_credentials(user_id, broker, api_key, secret_key, access_token, additional_params, role=role)

    @staticmethod
    def _validate_identifier(broker: str, identifier: str) -> None:
        """Refuse an identifier whose shape the broker could never have issued.

        A Dhan client id is numeric. `c7524fc5` was stored against the owner's account
        anyway, because nothing checked, and it was then supplied to every Dhan call --
        authentication, the websocket feed, and the order payload. Dhan answers all three
        with `401 Invalid_Authentication`, which is byte-identical to its answer for an
        expired token, so the real cause stayed hidden behind an expired token that was
        also, coincidentally, expired.

        Rejecting at the boundary is the only point where the stored value can still be
        corrected. Every later stage sees only the fact that authentication failed.

        The pattern is read from the authored ``BROKER_METADATA`` rather than through
        ``get_broker_metadata()``. That accessor returns the SDK registry's UI projection,
        which is assembled from a fixed key whitelist, so a key added here would not reach
        it at all -- and the first version of this guard read from there and silently
        accepted everything. A lookup failure is logged, not swallowed: a guard that
        cannot report itself is worse than no guard, because it reads as one that passed.
        """
        if not identifier:
            return  # an empty identifier is the caller's business, not this guard's
        try:
            from brokers.registry import BROKER_METADATA

            meta = BROKER_METADATA.get(broker) or {}
            pattern = meta.get("client_id_pattern")
        except Exception as exc:  # pragma: no cover - defensive
            logger.warning("identifier validation unavailable for %s: %s", broker, exc)
            raise ValueError(
                f"Cannot validate the {broker.title()} client ID, so the credential was not "
                f"saved rather than saved unverified. ({type(exc).__name__}: {exc})"
            ) from exc
        if not pattern or re.fullmatch(pattern, identifier):
            return
        raise ValueError(
            f"{broker.title()} client ID has the wrong shape. "
            f"This broker issues a numeric client ID (for example 1100793385), "
            f"but the value supplied looks like something else. "
            f"Check that you copied the Client ID and not the app id, a UUID fragment, "
            f"or the access token."
        )

    async def delete_credentials(self, user_id: str, broker: str, *, role: str = EXECUTION) -> bool:
        return await self._repo.delete_credentials(user_id, broker, role=role)

    async def activate_broker(self, user_id: str, broker: str, *, role: str = EXECUTION) -> bool:
        return await self._repo.activate_broker(user_id, broker, role=role)

    async def get_auth_url(self, user_id: str, broker: str) -> str:
        cred = await self._repo.get_by_user_and_broker(user_id, broker)
        if not cred:
            raise ValueError(f"Save {broker.title()} credentials first")
        cred_full = await self._repo.get_by_user_and_broker_full(user_id, broker)
        client_id = self._decrypt(cred_full.encrypted_api_key) if cred_full else ""
        if not client_id:
            raise ValueError(f"Decrypted client ID not found for {broker}")

        state = secrets.token_urlsafe(32)
        await cache.set(f"oauth_state:{state}", f"{user_id}:{broker}", ttl=STATE_TTL)

        provider = get_oauth_provider(broker)
        config = BrokerOAuthConfig(client_id=client_id, redirect_uri=get_redirect_uri(broker))
        return provider.build_auth_url(config, state)

    async def re_auth(self, user_id: str, broker: str) -> str:
        cred = await self._repo.get_by_user_and_broker(user_id, broker)
        if not cred:
            raise ValueError(f"No {broker.title()} credentials found")
        get_oauth_provider(broker)
        await self._repo.clear_access_token(cred.id)
        return await self.get_auth_url(user_id, broker)

    async def exchange_code(self, user_id: str, broker: str, code: str) -> str:
        cred = await self._repo.get_by_user_and_broker_full(user_id, broker)
        if not cred:
            raise ValueError(f"No {broker.title()} credentials found")

        client_id = self._decrypt(cred.encrypted_api_key)
        secret_key = self._decrypt(cred.encrypted_secret_key)

        provider = get_oauth_provider(broker)
        config = BrokerOAuthConfig(client_id=client_id, redirect_uri=get_redirect_uri(broker))
        result = await provider.exchange_code(config, secret_key, code)

        await self._repo.update_access_token(cred.id, result.access_token, result.refresh_token)
        return f"{broker.title()} authenticated successfully!"

    async def _dhan_app(self, user_id: str) -> tuple[object, str, str, str]:
        cred = await self._repo.get_by_user_and_broker_full(user_id, "dhan")
        if not cred:
            raise ValueError("Save your Dhan keys first")
        client_id = self._decrypt(cred.encrypted_api_key)
        app_secret = self._decrypt(cred.encrypted_secret_key)
        app_id = str((cred.additional_params or {}).get("app_id") or "").strip()
        if not (client_id and app_secret and app_id):
            raise ValueError("Dhan needs your Client ID, API key and API secret. Connect Dhan again.")
        return cred, client_id, app_id, app_secret

    async def dhan_login_url(self, user_id: str) -> str:
        """Start a Dhan login (consent flow); see ``broker_connect.dhan_consent``."""
        from broker_connect.dhan_consent import generate_consent
        from core.http_client import get_http_client

        _, client_id, app_id, app_secret = await self._dhan_app(user_id)
        return await generate_consent(await get_http_client(), client_id, app_id, app_secret)

    async def dhan_exchange(self, user_id: str, token_id: str) -> None:
        """Finish a Dhan login with the ``tokenId`` Dhan sent back, and store the token."""
        from broker_connect.dhan_consent import consume_consent
        from core.http_client import get_http_client

        if not token_id:
            raise ValueError("Dhan did not send a login token back")
        cred, client_id, app_id, app_secret = await self._dhan_app(user_id)
        data = await consume_consent(await get_http_client(), token_id, app_id, app_secret)
        returned = str(data.get("dhanClientId") or "")
        if returned and returned != client_id:
            raise ValueError("You logged in to a different Dhan account than the one saved here")
        await self._repo.update_access_token(cred.id, data["accessToken"])

    async def handle_callback(self, broker: str, code: str, state: str | None) -> tuple[bool, str]:
        if not state:
            return False, "Missing state parameter"
        try:
            mapping = await cache.get(f"oauth_state:{state}")
            if not mapping:
                return False, "Invalid or expired state parameter"
            await cache.delete(f"oauth_state:{state}")
            user_id, stored_broker = mapping.split(":", 1)
            if stored_broker != broker:
                return False, "Broker mismatch in state"

            cred = await self._repo.get_by_user_and_broker_full(user_id, broker)
            if not cred:
                return False, f"No {broker.title()} credentials found"

            client_id = self._decrypt(cred.encrypted_api_key)
            secret_key = self._decrypt(cred.encrypted_secret_key)

            provider = get_oauth_provider(broker)
            config = BrokerOAuthConfig(client_id=client_id, redirect_uri=get_redirect_uri(broker))
            result = await provider.exchange_code(config, secret_key, code)
            await self._repo.update_access_token(cred.id, result.access_token, result.refresh_token)
            return True, "success"
        except Exception as e:
            logger.error("%s callback failed: %s", broker, e)
            return False, str(e)

    def _decrypt(self, encrypted: str | None) -> str:
        from core.security import decrypt_broker_credentials
        if not encrypted:
            return ""
        return decrypt_broker_credentials(encrypted)

    def _broker_supported(self, broker: str) -> bool:
        from brokers import list_brokers
        return broker in list_brokers()
