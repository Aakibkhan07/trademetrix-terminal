"""Supabase persistence for the Trade Tracker (service role; RLS lets users read their own)."""

from __future__ import annotations

import logging
from datetime import UTC, date, datetime

from core.db import async_supabase, get_supabase
from tracker.models import SUPPORTED_BROKERS, TradeRow

logger = logging.getLogger(__name__)

TRADES = "tracker_trades"
SYNC = "tracker_sync_state"
ALERTS = "tracker_alert_levels"
NOTES = "tracker_notifications"


async def _run(fn):
    return await async_supabase(fn)


async def sync_targets() -> list[tuple[str, str]]:
    """Every (user_id, broker) with stored credentials for a broker the tracker can read."""
    sb = get_supabase()
    res = await _run(lambda: sb.table("broker_credentials").select("user_id, broker").in_("broker", list(SUPPORTED_BROKERS)).execute())
    seen, out = set(), []
    for row in res.data or []:
        k = (row["user_id"], row["broker"])
        if k not in seen:
            seen.add(k)
            out.append(k)
    return out


async def existing_keys(user_id: str, broker: str, sessions: set[date]) -> set[str]:
    if not sessions:
        return set()
    sb = get_supabase()
    res = await _run(lambda: sb.table(TRADES).select("broker_trade_key")
                     .eq("user_id", user_id).eq("broker", broker)
                     .in_("session_date", [d.isoformat() for d in sessions]).execute())
    return {r["broker_trade_key"] for r in res.data or []}


async def insert_new(user_id: str, rows: list[TradeRow]) -> list[TradeRow]:
    """Insert rows not stored yet. Returns the rows that were new.

    Dedupe happens twice: against what is already stored, and by the table's unique key
    (user_id, broker, broker_trade_key) so a race between two sync cycles cannot double-count.
    """
    if not rows:
        return []
    broker = rows[0].broker
    have = await existing_keys(user_id, broker, {r.session_date for r in rows})
    new = [r for r in rows if r.broker_trade_key not in have]
    if not new:
        return []
    sb = get_supabase()
    payload = [r.to_db(user_id) for r in new]
    await _run(lambda: sb.table(TRADES).upsert(payload, on_conflict="user_id,broker,broker_trade_key", ignore_duplicates=True).execute())
    return new


async def set_sync_state(user_id: str, broker: str, status: str, error: str = "", trades_today: int | None = None) -> None:
    sb = get_supabase()
    row = {
        "user_id": user_id, "broker": broker, "status": status,
        "last_error": error[:500], "updated_at": datetime.now(UTC).isoformat(),
    }
    if status == "ok":
        row["last_synced_at"] = row["updated_at"]
    if trades_today is not None:
        row["trades_today"] = trades_today
    try:
        await _run(lambda: sb.table(SYNC).upsert(row, on_conflict="user_id,broker").execute())
    except Exception as e:  # noqa: BLE001 - status bookkeeping must not break a sync
        logger.warning("Could not save tracker sync state for %s/%s: %s", user_id, broker, e)


async def sync_states(user_id: str) -> list[dict]:
    sb = get_supabase()
    res = await _run(lambda: sb.table(SYNC).select("*").eq("user_id", user_id).execute())
    return res.data or []


async def session_trades(user_id: str | None, session: date, broker: str | None = None) -> list[dict]:
    sb = get_supabase()

    def q():
        query = sb.table(TRADES).select("*").eq("session_date", session.isoformat())
        if user_id:
            query = query.eq("user_id", user_id)
        if broker:
            query = query.eq("broker", broker)
        return query.order("traded_at", desc=True).limit(5000).execute()

    res = await _run(q)
    return res.data or []


async def latest_session(user_id: str) -> date | None:
    sb = get_supabase()
    res = await _run(lambda: sb.table(TRADES).select("session_date").eq("user_id", user_id).order("session_date", desc=True).limit(1).execute())
    rows = res.data or []
    return date.fromisoformat(rows[0]["session_date"]) if rows else None


async def get_alert_levels(user_id: str) -> dict:
    sb = get_supabase()
    res = await _run(lambda: sb.table(ALERTS).select("*").eq("user_id", user_id).limit(1).execute())
    rows = res.data or []
    return rows[0] if rows else {"user_id": user_id, "daily_loss_alert": 5000, "trades_alert": 40,
                                 "last_loss_alert_session": None, "last_trades_alert_session": None}


async def save_alert_levels(user_id: str, **fields) -> dict:
    sb = get_supabase()
    row = {"user_id": user_id, **fields, "updated_at": datetime.now(UTC).isoformat()}
    res = await _run(lambda: sb.table(ALERTS).upsert(row, on_conflict="user_id").execute())
    return (res.data or [row])[0]


async def add_notification(user_id: str, kind: str, title: str, body: str) -> None:
    sb = get_supabase()
    try:
        await _run(lambda: sb.table(NOTES).insert({"user_id": user_id, "kind": kind, "title": title[:200], "body": body[:1000]}).execute())
    except Exception as e:  # noqa: BLE001
        logger.warning("Could not store tracker notification for %s: %s", user_id, e)


async def list_notifications(user_id: str, limit: int = 50) -> list[dict]:
    sb = get_supabase()
    res = await _run(lambda: sb.table(NOTES).select("*").eq("user_id", user_id).order("created_at", desc=True).limit(limit).execute())
    return res.data or []


async def mark_notifications_read(user_id: str) -> None:
    sb = get_supabase()
    await _run(lambda: sb.table(NOTES).update({"read_at": datetime.now(UTC).isoformat()}).eq("user_id", user_id).is_("read_at", "null").execute())


async def user_email(user_id: str) -> str:
    sb = get_supabase()
    try:
        res = await _run(lambda: sb.table("profiles").select("email").eq("id", user_id).limit(1).execute())
        rows = res.data or []
        return rows[0].get("email", "") if rows else ""
    except Exception:  # noqa: BLE001
        return ""
