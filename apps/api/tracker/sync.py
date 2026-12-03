"""Trade-book sync: pulls each client's executed trades from their broker into Supabase.

Read-only by construction. The service authenticates through ``TokenManager`` (the same
encrypted credentials the Brokers page stores) and then calls only a trade-book reader,
which issues a single GET. No adapter order method is reachable from here.

Schedule (IST, trading days only):
* 09:15-15:30  every ``OPEN_INTERVAL_S`` seconds
* 15:30-15:45  one final pass, so late fills and exchange corrections land
* otherwise     idle, checking once a minute
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from datetime import date, time

from brokers import create_broker
from brokers.token_manager import TokenManager
from core.exceptions import BrokerTokenExpiredError
from tracker import pnl, store
from tracker.models import SUPPORTED_BROKERS, ist_now
from tracker.readers import READERS, TrackerAuthError, TrackerFetchError

logger = logging.getLogger(__name__)

OPEN_INTERVAL_S = 20
IDLE_INTERVAL_S = 60
MAX_CONCURRENT = 8
MAX_FILL_NOTIFICATIONS_PER_SYNC = 10
OPEN, CLOSE, FINAL_SYNC_END = time(9, 15), time(15, 30), time(15, 45)


@dataclass
class SyncResult:
    user_id: str
    broker: str
    status: str  # ok / token_expired / error / unsupported
    fetched: int = 0
    new: int = 0
    error: str = ""


def is_trading_day(d: date) -> bool:
    from market.status import market_status_service

    return d.weekday() < 5 and d.strftime("%Y-%m-%d") not in getattr(market_status_service, "_holidays", [])


def fills_from_rows(rows: list[dict]) -> list[pnl.Fill]:
    return [pnl.Fill(r["broker_trade_key"], r["broker"], r["symbol"], r["product"], r["side"], int(r["quantity"]), float(r["price"]), r["traded_at"]) for r in rows]


class TrackerSyncService:
    def __init__(self) -> None:
        self._sem = asyncio.Semaphore(MAX_CONCURRENT)
        self._final_done_for: date | None = None
        self._stopping = False

    # ---------------------------------------------------------------- one account

    async def sync_user_broker(self, user_id: str, broker: str) -> SyncResult:
        if broker not in SUPPORTED_BROKERS or broker not in READERS:
            return SyncResult(user_id, broker, "unsupported")
        async with self._sem:
            try:
                session = await TokenManager(user_id, broker).get_session()
                adapter = create_broker(broker)
                await adapter.authenticate(session)
                rows = await READERS[broker](adapter)
            except (BrokerTokenExpiredError, TrackerAuthError) as e:
                await store.set_sync_state(user_id, broker, "token_expired", str(e))
                return SyncResult(user_id, broker, "token_expired", error=str(e))
            except (TrackerFetchError, ValueError, RuntimeError) as e:
                logger.warning("Tracker sync failed for %s/%s: %s", user_id, broker, e)
                await store.set_sync_state(user_id, broker, "error", str(e))
                return SyncResult(user_id, broker, "error", error=str(e))

            new = await store.insert_new(user_id, rows)
            await store.set_sync_state(user_id, broker, "ok", trades_today=len(rows))
            if new:
                await self._after_new_fills(user_id, new)
            return SyncResult(user_id, broker, "ok", fetched=len(rows), new=len(new))

    async def _after_new_fills(self, user_id: str, new) -> None:
        for r in sorted(new, key=lambda x: x.traded_at)[-MAX_FILL_NOTIFICATIONS_PER_SYNC:]:
            await store.add_notification(
                user_id, "fill", f"Trade filled · {r.broker.title()}",
                f"{r.side} {r.display_symbol} · {r.quantity} @ ₹{r.price:,.2f}",
            )
        await self.check_alert_levels(user_id, new[0].session_date)

    async def check_alert_levels(self, user_id: str, session: date) -> None:
        """Notify once per session when realised loss or trade count crosses the client's level.

        Notification only. The tracker cannot stop, close or cancel anything.
        """
        levels = await store.get_alert_levels(user_id)
        rows = await store.session_trades(user_id, session)
        result = pnl.compute(fills_from_rows(rows))
        s = session.isoformat()
        updates = {}
        loss_level = float(levels.get("daily_loss_alert") or 0)
        if loss_level and result.realised_total <= -loss_level and levels.get("last_loss_alert_session") != s:
            body = f"Today's realised loss is ₹{-result.realised_total:,.0f}, above your alert level of ₹{loss_level:,.0f}."
            await store.add_notification(user_id, "loss_alert", "Loss alert", body)
            email = await store.user_email(user_id)
            if email:
                from core.notifications import send_alert_email

                await send_alert_email(email, "Trade Metrix · Loss alert", body)
            updates["last_loss_alert_session"] = s
        trades_level = int(levels.get("trades_alert") or 0)
        if trades_level and len(rows) >= trades_level and levels.get("last_trades_alert_session") != s:
            await store.add_notification(user_id, "trades_alert", "Trade count alert",
                                         f"{len(rows)} trades today, at or above your alert level of {trades_level}.")
            updates["last_trades_alert_session"] = s
        if updates:
            await store.save_alert_levels(user_id, **{k: v for k, v in levels.items() if k in ("daily_loss_alert", "trades_alert")}, **updates)

    # ---------------------------------------------------------------- everyone

    async def sync_all(self) -> list[SyncResult]:
        targets = await store.sync_targets()
        results = await asyncio.gather(*(self.sync_user_broker(u, b) for u, b in targets), return_exceptions=True)
        out = []
        for r in results:
            if isinstance(r, Exception):
                logger.error("Tracker sync task crashed: %s", r)
            else:
                out.append(r)
        if out:
            logger.info("Tracker sync: %d accounts, %d new fills, %d token expired, %d errors",
                        len(out), sum(r.new for r in out),
                        sum(r.status == "token_expired" for r in out), sum(r.status == "error" for r in out))
        return out

    def next_action(self) -> str:
        """'sync' or 'idle' for this moment (IST)."""
        now = ist_now()
        if not is_trading_day(now.date()):
            return "idle"
        t = now.time()
        if OPEN <= t <= CLOSE:
            return "sync"
        if CLOSE < t <= FINAL_SYNC_END and self._final_done_for != now.date():
            self._final_done_for = now.date()
            return "sync"
        return "idle"

    async def run_forever(self) -> None:
        logger.info("Tracker sync loop started")
        while not self._stopping:
            action = self.next_action()
            if action == "sync":
                try:
                    await self.sync_all()
                except Exception as e:  # noqa: BLE001 - the loop must survive a bad cycle
                    logger.exception("Tracker sync cycle failed: %s", e)
                await asyncio.sleep(OPEN_INTERVAL_S)
            else:
                await asyncio.sleep(IDLE_INTERVAL_S)

    def stop(self) -> None:
        self._stopping = True


tracker_sync_service = TrackerSyncService()
