"""Last traded prices for paper trading, from the broker feed only.

Paper fills and paper mark-to-market must use the market's real last price. Before
this module two places moved a paper position's price with ``random.uniform(-1.5%,
+1.5%)`` on every read during market hours, so paper P&L was noise, not performance.

Source order:
1. the user's own Fyers session;
2. any active Fyers connection in this deployment (the same rule the option chain
   already follows), so a paper-only user still sees real prices;
3. the in-process quote cache (30 s TTL), which only ever holds broker or exchange
   prices.

A symbol with no price is simply absent from the result. Callers keep the last known
price and never make one up.
"""

from __future__ import annotations

import logging

from market.cache import market_cache

logger = logging.getLogger(__name__)

#: Fyers accepts many symbols per /data/quotes call; stay well under its limit.
_BATCH = 50


async def _user_fyers_session(user_id: str) -> tuple[str, str] | None:
    if not user_id:
        return None
    try:
        from brokers.token_manager import TokenManager

        session = await TokenManager(user_id, "fyers").get_session()
        if session and session.get("access_token"):
            return session.get("client_id", ""), session["access_token"]
    except Exception as exc:  # noqa: BLE001 - no session is a normal state
        logger.debug("No Fyers session for %s: %s", user_id, exc)
    return None


async def _shared_fyers_session() -> tuple[str, str] | None:
    try:
        from core.db import async_supabase, get_supabase
        from core.security import decrypt_broker_credentials

        supabase = get_supabase()
        active = await async_supabase(
            lambda: supabase.table("broker_credentials").select("*")
            .eq("broker", "fyers").eq("is_active", True).execute()
        )
        for cred in (active.data or []) if active else []:
            try:
                client_id = decrypt_broker_credentials(cred.get("encrypted_api_key", ""))
                token = decrypt_broker_credentials(cred.get("encrypted_access_token", ""))
            except Exception:  # noqa: BLE001 - try the next connection
                continue
            if client_id and token:
                return client_id, token
    except Exception as exc:  # noqa: BLE001
        logger.debug("No shared Fyers session: %s", exc)
    return None


def _price_of(quote) -> float:
    if quote is None:
        return 0.0
    if isinstance(quote, dict):
        return float(quote.get("last_price") or quote.get("ltp") or 0.0)
    return float(getattr(quote, "last_price", 0.0) or 0.0)


async def _from_fyers(session: tuple[str, str], symbols: list[str]) -> dict[str, float]:
    from brokers.fyers_adapter import FyersAdapter

    adapter = FyersAdapter()
    await adapter.authenticate({"client_id": session[0], "access_token": session[1]})
    out: dict[str, float] = {}
    for i in range(0, len(symbols), _BATCH):
        chunk = symbols[i:i + _BATCH]
        try:
            quotes = await adapter.get_quotes(chunk)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Fyers quotes failed for %d symbols: %s", len(chunk), exc)
            continue
        for q in quotes or []:
            price = _price_of(q)
            sym = getattr(q, "symbol", "") or ""
            if price > 0 and sym in chunk:
                out[sym] = price
                market_cache.put_quote(sym, {"last_price": price, "ltp": price})
    return out


async def live_ltps(symbols: list[str], *, user_id: str = "") -> dict[str, float]:
    """Real last prices for ``symbols``; missing ones are left out."""
    wanted = [s for s in dict.fromkeys(symbols) if s]
    if not wanted:
        return {}
    prices: dict[str, float] = {}
    tried: set[tuple[str, str]] = set()
    for get_session in (lambda: _user_fyers_session(user_id), _shared_fyers_session):
        missing = [s for s in wanted if s not in prices]
        if not missing:
            break
        session = await get_session()
        if not session or session in tried:
            continue
        tried.add(session)
        try:
            prices.update(await _from_fyers(session, missing))
        except Exception as exc:  # noqa: BLE001
            logger.warning("Live price lookup failed: %s", exc)
    for s in wanted:
        if s not in prices:
            cached = _price_of(market_cache.get_quote(s))
            if cached > 0:
                prices[s] = cached
    return prices
