"""Trade Tracker API: read-only views of clients' own trades, positions and P&L.

Every endpoint here reads. None places, modifies or cancels an order.
"""

from __future__ import annotations

import logging
from datetime import UTC, date, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from brokers import create_broker
from brokers.token_manager import TokenManager
from core.deps import get_current_user, require_admin
from core.models import UserProfile
from tracker import pnl, store
from tracker.models import SUPPORTED_BROKERS, ist_now
from tracker.sync import fills_from_rows, tracker_sync_service

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/tracker", tags=["tracker"])

MANUAL_SYNC_MIN_GAP_S = 10


async def _resolve_session(user_id: str, requested: date | None) -> date:
    """The requested day, else today once the market has opened, else the last day with trades."""
    if requested:
        return requested
    from tracker.sync import OPEN, is_trading_day

    now = ist_now()
    if is_trading_day(now.date()) and now.time() >= OPEN:
        return now.date()
    return await store.latest_session(user_id) or now.date()


def _with_pnl(rows: list[dict]) -> tuple[list[dict], pnl.PnlResult]:
    result = pnl.compute(fills_from_rows(rows))
    out = []
    for r in rows:
        k = r["broker_trade_key"]
        out.append({
            "id": r.get("id"), "broker": r["broker"], "symbol": r["display_symbol"], "broker_symbol": r["symbol"],
            "exchange": r["exchange"], "segment": r["segment"], "product": r["product"], "side": r["side"],
            "quantity": r["quantity"], "price": float(r["price"]), "value": float(r.get("value") or 0),
            "traded_at": r["traded_at"], "order_id": r["order_id"],
            "realised_pnl": result.realised_by_fill.get(k, 0.0),
            "closes_holding": k in result.holding_sales,
        })
    return out, result


@router.get("/trades")
async def list_trades(
    session: date | None = Query(None, description="Trading day (IST). Defaults to the current session."),
    broker: str | None = Query(None),
    user: UserProfile = Depends(get_current_user),
):
    day = await _resolve_session(user.id, session)
    rows = await store.session_trades(user.id, day, broker)
    trades, _ = _with_pnl(rows)
    return {"session": day.isoformat(), "count": len(trades), "trades": trades}


@router.get("/summary")
async def summary(session: date | None = Query(None), user: UserProfile = Depends(get_current_user)):
    day = await _resolve_session(user.id, session)
    rows = await store.session_trades(user.id, day)
    trades, result = _with_pnl(rows)
    by_broker: dict[str, dict] = {}
    by_segment: dict[str, dict] = {}
    for t in trades:
        for bucket, key in ((by_broker, t["broker"]), (by_segment, t["segment"])):
            b = bucket.setdefault(key, {"trades": 0, "realised_pnl": 0.0, "turnover": 0.0})
            b["trades"] += 1
            b["realised_pnl"] = round(b["realised_pnl"] + t["realised_pnl"], 2)
            b["turnover"] = round(b["turnover"] + t["value"], 2)
    return {
        "session": day.isoformat(),
        "trades": len(trades),
        "turnover": round(sum(t["value"] for t in trades), 2),
        "realised_pnl": result.realised_total,
        "charges_included": False,
        "by_broker": by_broker,
        "by_segment": by_segment,
        "open_from_fills": [p.__dict__ for p in result.positions],
        "sync": await store.sync_states(user.id),
    }


@router.get("/positions")
async def live_positions(user: UserProfile = Depends(get_current_user)):
    """Positions as each broker reports them right now (broker-calculated MTM)."""
    states = await store.sync_states(user.id)
    brokers = sorted({s["broker"] for s in states} & set(SUPPORTED_BROKERS))
    out, errors = [], []
    for b in brokers:
        try:
            session = await TokenManager(user.id, b).get_session()
            adapter = create_broker(b)
            await adapter.authenticate(session)
            for p in await adapter.get_positions():  # GET only
                if not p.quantity and not p.realised_pnl:
                    continue
                out.append({"broker": b, "symbol": p.symbol, "quantity": p.quantity, "product": str(p.product),
                            "avg_buy": p.average_buy_price, "avg_sell": p.average_sell_price,
                            "unrealised_pnl": p.unrealised_pnl, "realised_pnl": p.realised_pnl, "m2m": p.m2m})
        except Exception as e:  # noqa: BLE001 - one broker failing must not hide the others
            errors.append({"broker": b, "error": str(e)[:200]})
    return {"positions": out, "errors": errors, "as_of": datetime.now(UTC).isoformat()}


@router.get("/sync-status")
async def sync_status(user: UserProfile = Depends(get_current_user)):
    return {"brokers": await store.sync_states(user.id)}


@router.post("/sync")
async def sync_now(user: UserProfile = Depends(get_current_user)):
    """Pull the caller's trade books now (e.g. right after linking a broker)."""
    states = {s["broker"]: s for s in await store.sync_states(user.id)}
    targets = [b for u, b in await store.sync_targets() if u == user.id]
    if not targets:
        raise HTTPException(status_code=400, detail="Link a supported broker first (Fyers or Dhan).")
    results = []
    for b in targets:
        last = states.get(b, {}).get("last_synced_at")
        if last and datetime.now(UTC) - datetime.fromisoformat(last.replace("Z", "+00:00")) < timedelta(seconds=MANUAL_SYNC_MIN_GAP_S):
            results.append({"broker": b, "status": "skipped", "reason": "synced a few seconds ago"})
            continue
        r = await tracker_sync_service.sync_user_broker(user.id, b)
        results.append({"broker": b, "status": r.status, "fetched": r.fetched, "new": r.new, "error": r.error})
    return {"results": results}


class AlertLevels(BaseModel):
    daily_loss_alert: float = Field(5000, ge=0, le=1e8)
    trades_alert: int = Field(40, ge=0, le=10_000)


@router.get("/alerts")
async def get_alerts(user: UserProfile = Depends(get_current_user)):
    lv = await store.get_alert_levels(user.id)
    return {"daily_loss_alert": lv.get("daily_loss_alert"), "trades_alert": lv.get("trades_alert")}


@router.put("/alerts")
async def put_alerts(body: AlertLevels, user: UserProfile = Depends(get_current_user)):
    saved = await store.save_alert_levels(user.id, daily_loss_alert=body.daily_loss_alert, trades_alert=body.trades_alert)
    return {"daily_loss_alert": saved.get("daily_loss_alert"), "trades_alert": saved.get("trades_alert")}


@router.get("/notifications")
async def notifications(user: UserProfile = Depends(get_current_user)):
    items = await store.list_notifications(user.id)
    return {"unread": sum(1 for n in items if not n.get("read_at")), "items": items}


@router.post("/notifications/read")
async def notifications_read(user: UserProfile = Depends(get_current_user)):
    await store.mark_notifications_read(user.id)
    return {"ok": True}


# ---------------------------------------------------------------- admin (read-only)

@router.get("/admin/clients")
async def admin_clients(session: date | None = Query(None), _: UserProfile = Depends(require_admin)):
    """Per-client trades and realised P&L for a session, plus each broker's sync status."""
    day = session or ist_now().date()
    rows = await store.session_trades(None, day)
    per_user: dict[str, list[dict]] = {}
    for r in rows:
        per_user.setdefault(r["user_id"], []).append(r)
    clients = []
    for uid, urows in per_user.items():
        result = pnl.compute(fills_from_rows(urows))
        clients.append({"user_id": uid, "trades": len(urows), "realised_pnl": result.realised_total,
                        "turnover": round(sum(float(r.get("value") or 0) for r in urows), 2),
                        "brokers": sorted({r["broker"] for r in urows})})
    clients.sort(key=lambda c: c["realised_pnl"])
    return {"session": day.isoformat(), "clients": clients}


@router.get("/admin/trades")
async def admin_trades(session: date | None = Query(None), user_id: str | None = Query(None), _: UserProfile = Depends(require_admin)):
    day = session or ist_now().date()
    rows = await store.session_trades(user_id, day)
    trades, _r = _with_pnl(rows)
    for t, r in zip(trades, rows):
        t["user_id"] = r["user_id"]
    return {"session": day.isoformat(), "count": len(trades), "trades": trades}
