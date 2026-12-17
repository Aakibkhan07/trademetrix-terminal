"""Keeps the shared market-data feed running during market hours.

Before this, the broker feed only started when a browser called
``POST /marketdata/feed/start``. With nobody on a market page the feed was off: the
price strip showed "--" and strategies that wait for ticks got none. Every page load
also stopped and restarted the running feed, which Fyers answered with
"Too many requests".

The keeper owns the feed instead. Each pass, during market hours, it starts the feed
if none is running, using the most recently refreshed broker login that still has a
valid token. It only reads prices: it never places or changes an order.
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from datetime import UTC, datetime, time as dtime, timedelta, timezone

logger = logging.getLogger(__name__)

IST = timezone(timedelta(hours=5, minutes=30), "IST")

#: Start a little before the 09:15 open so the strip is live at the bell, and keep the
#: feed going a few minutes after 15:30 for the closing prints.
FEED_WINDOW_START = dtime(9, 0)
FEED_WINDOW_END = dtime(15, 40)

#: Brokers whose market-data feed the shared socket can run.
FEED_BROKERS = ("fyers", "dhan")

CHECK_INTERVAL_SEC = int(os.getenv("FEED_KEEPER_INTERVAL_SEC", "60"))

#: Render's free plan puts a service to sleep after ~15 minutes with no request from
#: outside, which stops the feed and every strategy until someone opens the site.
#: During market hours the keeper calls the service's own public address every few
#: minutes; that call comes back in through Render's router, so it counts as traffic.
#: Render sets ``RENDER_EXTERNAL_URL`` itself. ``KEEP_AWAKE_URLS`` (comma separated)
#: adds more addresses, for example the web front end.
KEEP_AWAKE_EVERY_SEC = int(os.getenv("KEEP_AWAKE_EVERY_SEC", "300"))


def keep_awake_urls() -> list[str]:
    if os.getenv("KEEP_AWAKE_ENABLED", "true").strip().lower() in {"0", "false", "no", "off"}:
        return []
    urls: list[str] = []
    own = os.getenv("RENDER_EXTERNAL_URL", "").strip().rstrip("/")
    if own:
        urls.append(f"{own}/health/live")
    for extra in os.getenv("KEEP_AWAKE_URLS", "").split(","):
        extra = extra.strip()
        if extra.startswith("https://") and extra not in urls:
            urls.append(extra)
    return urls


async def ping_keep_awake(urls: list[str] | None = None) -> int:
    """Call each keep-awake address once. Returns how many answered below 500."""
    urls = keep_awake_urls() if urls is None else urls
    if not urls:
        return 0
    import httpx

    ok = 0
    async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as client:
        for url in urls:
            try:
                r = await client.get(url, headers={"User-Agent": "trademetrix-keep-awake"})
                if r.status_code < 500:
                    ok += 1
                else:
                    logger.warning("Keep-awake ping %s answered %s", url, r.status_code)
            except Exception as e:  # noqa: BLE001 - a failed ping must not stop the keeper
                logger.warning("Keep-awake ping %s failed: %s", url, e)
    return ok


#: Index symbols that tick every second while the market is open. When none of them has
#: ticked for STALL_SEC the feed is treated as stuck and restarted.
STALL_PROBES = ("NSE:NIFTY50-INDEX", "BSE:SENSEX-INDEX")
STALL_SEC = int(os.getenv("FEED_STALL_SEC", "180"))
#: Never restart a stalled feed more often than this, so a broker outage cannot cause a
#: restart loop.
STALL_RESTART_GAP_SEC = 300
_last_feed_start: float = 0.0


def market_open_ist(now: datetime | None = None) -> bool:
    ist = (now or datetime.now(UTC)).astimezone(IST)
    if ist.weekday() >= 5:
        return False
    return dtime(9, 16) <= ist.time() <= dtime(15, 29)


def feed_stalled(ages: dict[str, float | None], seconds_since_start: float,
                 now: datetime | None = None) -> bool:
    """True when the market is open and no probe index has ticked for STALL_SEC.

    ``ages`` maps each probe to seconds since its last tick (None: never ticked).
    A feed younger than STALL_SEC is never called stalled.
    """
    if not market_open_ist(now) or seconds_since_start < STALL_SEC:
        return False
    for sym in STALL_PROBES:
        age = ages.get(sym)
        if age is not None and age <= STALL_SEC:
            return False
    return True


def in_feed_window(now: datetime | None = None) -> bool:
    ist = (now or datetime.now(UTC)).astimezone(IST)
    if ist.weekday() >= 5:
        return False
    return FEED_WINDOW_START <= ist.time() <= FEED_WINDOW_END


def default_feed_symbols() -> list[str]:
    from routes.v1_marketdata import MAJOR_INDICES, MAJOR_STOCKS

    return [s["symbol"] for s in MAJOR_INDICES + MAJOR_STOCKS]


def _token_usable(row: dict, now: datetime) -> bool:
    if not row.get("encrypted_access_token") and not (
        row.get("broker") == "dhan" and row.get("encrypted_secret_key")
    ):
        return False
    if row.get("is_active") is False:
        return False
    if str(row.get("token_status") or "").lower() in {"expired", "invalid", "revoked"}:
        return False
    expires = row.get("token_expires_at")
    if expires:
        try:
            exp = datetime.fromisoformat(str(expires).replace("Z", "+00:00"))
            if exp.tzinfo is None:
                exp = exp.replace(tzinfo=UTC)
            if exp <= now:
                return False
        except ValueError:
            pass
    return True


def pick_feed_owner(rows: list[dict], now: datetime | None = None) -> tuple[str, str] | None:
    """Return ``(user_id, broker)`` of the login the feed should use, or None.

    ``FEED_OWNER_USER_ID`` pins one user when set. Otherwise the most recently updated
    usable login wins, Fyers before Dhan when both were updated at the same moment.
    """
    now = now or datetime.now(UTC)
    pinned = os.getenv("FEED_OWNER_USER_ID", "").strip()
    usable = [
        r for r in rows
        if r.get("broker") in FEED_BROKERS
        and _token_usable(r, now)
        and (not pinned or r.get("user_id") == pinned)
    ]
    if not usable:
        return None
    usable.sort(
        key=lambda r: (str(r.get("updated_at") or ""), r.get("broker") == "fyers"),
        reverse=True,
    )
    best = usable[0]
    return str(best["user_id"]), str(best["broker"])


async def _load_credential_rows() -> list[dict]:
    from core.db import async_supabase, get_supabase

    supabase = get_supabase()
    res = await async_supabase(
        lambda: supabase.table("broker_credentials")
        .select(
            "user_id,broker,is_active,token_status,token_expires_at,updated_at,"
            "encrypted_access_token,encrypted_secret_key"
        )
        .in_("broker", list(FEED_BROKERS))
        .execute()
    )
    return list(res.data or [])


def _row_token(row: dict) -> str:
    from core.security import decrypt_broker_credentials

    enc = row.get("encrypted_access_token") or (
        row.get("encrypted_secret_key") if row.get("broker") == "dhan" else None
    )
    return decrypt_broker_credentials(enc) if enc else ""


def login_changed(rows: list[dict], broker: str, started_hash: str | None,
                  now: datetime | None = None, token_of=None) -> bool:
    """True when the login the feed would use now holds a different token than the running feed.

    A feed keeps the token it started with. If that token had expired, the feed gives up
    on the broker and streams from the fallback for the rest of the day, so a morning
    re-auth never reached it. A new token means the feed should restart on it. The
    tokens are compared decrypted: the stored ciphertext changes on every re-encrypt.
    """
    from market.data_socket import token_fingerprint

    token_of = token_of or _row_token
    if started_hash is None:
        return False
    owner = pick_feed_owner(rows, now)
    if owner is None or owner[1] != broker:
        return False
    for r in rows:
        if (r.get("user_id"), r.get("broker")) == owner:
            try:
                current = token_of(r)
            except Exception as e:  # noqa: BLE001 - an unreadable row must not restart the feed
                logger.warning("Feed keeper could not read the %s token: %s", broker, e)
                return False
            return bool(current) and token_fingerprint(current) != started_hash
    return False


async def ensure_feed_running(reason: str = "keeper") -> str | None:
    """Start the shared feed if none is running, or restart it after a re-auth.

    Returns the running broker, if any.
    """
    from market.data_socket import shared_socket

    try:
        rows = await _load_credential_rows()
    except Exception as e:  # noqa: BLE001 - a DB blip must not kill the keeper
        logger.warning("Feed keeper could not read broker logins: %s", e)
        running = shared_socket.running_feeds()
        return running[0] if running else None

    global _last_feed_start
    running = shared_socket.running_feeds()
    if running:
        broker = running[0]
        if login_changed(rows, broker, shared_socket.feed_token_hash(broker)):
            logger.info("Feed keeper: %s login refreshed after the feed started, restarting the feed", broker)
            await shared_socket.stop_broker_feed(broker)
            reason = "re-auth"
        else:
            since = time.monotonic() - _last_feed_start if _last_feed_start else float("inf")
            status_fn = getattr(shared_socket, "feed_status", None)
            ages = status_fn(list(STALL_PROBES)).get("seconds_since_last_tick", {}) if status_fn else {}
            if not status_fn:
                return broker
            if not (feed_stalled(ages, since) and since >= STALL_RESTART_GAP_SEC):
                return broker
            logger.warning("Feed keeper: no index tick for %ss on %s (%s), restarting the feed", STALL_SEC, broker, ages)
            await shared_socket.stop_broker_feed(broker)
            reason = "stalled"

    owner = pick_feed_owner(rows)
    if owner is None:
        logger.info("Feed keeper: no broker login with a valid token, feed not started")
        return None
    user_id, broker = owner

    from market.alert_checker import start_alert_checker

    await start_alert_checker()
    symbols = default_feed_symbols()
    try:
        await shared_socket.start_broker_feed(user_id=user_id, broker_type=broker, symbols=symbols)
    except RuntimeError:
        # Another caller started it between our check and now.
        running = shared_socket.running_feeds()
        return running[0] if running else None
    _last_feed_start = time.monotonic()
    logger.info("Feed keeper started %s market feed (%s) with %d symbols", broker, reason, len(symbols))
    return broker


async def run_forever() -> None:
    logger.info("Market feed keeper running (every %ds, %s-%s IST on weekdays)",
                CHECK_INTERVAL_SEC, FEED_WINDOW_START, FEED_WINDOW_END)
    last_ping = 0.0
    loop = asyncio.get_running_loop()
    while True:
        try:
            if in_feed_window():
                await ensure_feed_running()
                if loop.time() - last_ping >= KEEP_AWAKE_EVERY_SEC:
                    last_ping = loop.time()
                    await ping_keep_awake()
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001 - keep the loop alive
            logger.warning("Feed keeper pass failed: %s", e)
        await asyncio.sleep(CHECK_INTERVAL_SEC)
