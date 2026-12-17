import asyncio
import logging
from datetime import UTC, datetime, timedelta, timezone
from typing import Any

from core.db import get_supabase
from core.deps import get_user_by_id
from core.models import Exchange, NormalizedOrder, OrderSide, OrderType, ProductType, UserProfile
from core.safe_query import async_safe_execute, async_safe_single
from engine.executor import ExecutionEngine
from engine.gate import execute_order

logger = logging.getLogger(__name__)

SQUAREOFF_TABLE = "squareoff_config"

#: The configured square-off time ("15:15") is Indian market time. The scheduler read
#: the server clock, which is UTC on Render, so 15:15 fired at 20:45 IST.
IST = timezone(timedelta(hours=5, minutes=30))

#: Seconds the scheduled square-off waits before it reads the paper book. The buyer
#: strategies flatten their own trades on the candle that closes at 15:20; letting them go
#: first stops both sides selling the same lot, which would leave a short behind.
AUTO_SQUAREOFF_GRACE_SECONDS = 45

DEFAULT_DAYS = [0, 1, 2, 3, 4]

INTRADAY_PRODUCTS = ("INTRADAY", "MIS")


def _is_intraday(position: Any) -> bool:
    return (getattr(position, "product", None) or "INTRADAY").upper() in INTRADAY_PRODUCTS


async def notify_open_carry_positions(user_id: str, positions: list[Any]) -> None:
    """Tell the user which delivery / carry-forward positions are still open before the close.

    These are never squared off. The note goes to the in-app bell (tracker_notifications) and,
    when the user has linked Telegram, to Telegram as well.
    """
    from core.telegram import telegram_gateway
    from tracker import store

    lines = []
    for p in positions:
        side = "Long" if p.quantity > 0 else "Short"
        pnl = float(getattr(p, "unrealised_pnl", 0.0) or 0.0)
        lines.append(
            f"{p.symbol} ({p.product}) {side} {abs(p.quantity)} @ {float(p.average_price or 0):.2f}, "
            f"unrealised P&L {pnl:+.2f}"
        )
    count = len(positions)
    title = f"{count} delivery position{'s' if count != 1 else ''} still open"
    body = "Still open going into the close and not squared off:\n" + "\n".join(lines)
    try:
        await store.add_notification(user_id, "position_update", title, body)
    except Exception as e:  # noqa: BLE001
        logger.warning("Carry position notification failed for %s: %s", user_id, e)
    try:
        await telegram_gateway.notify_user(user_id, f"{title}\n{body}")
    except Exception as e:  # noqa: BLE001
        logger.debug("Telegram carry update skipped for %s: %s", user_id, e)


def coerce_days(value: object, default: list[int] | None = None) -> list[int]:
    """Normalise whatever the `days` column returned into a list of weekday integers.

    `squareoff_config.days` is `integer[]`, and that is what `set_config` writes. But the column was
    declared `TEXT` in migration `20261003_02000`, and on a text column the write does not fail —
    PostgREST coerces the list to the string `'[0,1,2,3,4]'`. `20261003_07000` corrects the column,
    including any rows already coerced, but a string can still arrive from a database that predates
    the migration or from a direct edit, and the scheduler's only consumer is

        if current_dow not in days:

    which raises `TypeError: 'in <string>' requires string as left operand, not int`. That test sits
    inside the loop's own `try`, whose handler logs one line and abandons the whole
    `for row in configs` batch — so one malformed row silently stops square-off for *every* user,
    every thirty seconds, forever.

    Normalising here turns that total silent failure into correct behaviour, and turns genuinely
    unparseable input into the default rather than an exception. The `squareoff` migration is still
    the real fix; this is what stops the failure mode from being invisible in the meantime.
    """
    fallback = DEFAULT_DAYS if default is None else default
    if value is None:
        return list(fallback)
    if isinstance(value, (list, tuple)):
        out: list[int] = []
        for item in value:
            try:
                out.append(int(item))
            except (TypeError, ValueError):
                continue
        return out or list(fallback)
    if isinstance(value, str):
        text = value.strip().strip("[]{}").strip()
        if not text:
            return list(fallback)
        out = []
        for part in text.split(","):
            try:
                out.append(int(part.strip()))
            except (TypeError, ValueError):
                continue
        return out or list(fallback)
    return list(fallback)


class SquareoffConfigModel:
    def __init__(self, enabled: bool = False, time: str = "15:20", days: list[int] | None = None, user_id: str = ""):
        self.enabled = enabled
        self.time = time
        self.days = days or [0, 1, 2, 3, 4]
        self.user_id = user_id


class SquareoffService:
    def __init__(self) -> None:
        self._cache: dict[str, SquareoffConfigModel] = {}
        self._task: asyncio.Task | None = None
        self._fired: set[str] = set()

    async def get_config(self, user_id: str) -> dict:
        supabase = get_supabase()
        data = await async_safe_single(
            supabase.table(SQUAREOFF_TABLE).select("*").eq("user_id", user_id)
        )
        if not data:
            return {"enabled": False, "time": "15:20", "days": [0, 1, 2, 3, 4]}
        return {
            "enabled": data.get("enabled", False),
            "time": data.get("squareoff_time", "15:20"),
            "days": coerce_days(data.get("days")),
        }

    async def set_config(
        self, user_id: str, enabled: bool, time: str, days: list[int]
    ) -> dict:
        supabase = get_supabase()
        existing = await async_safe_single(
            supabase.table(SQUAREOFF_TABLE).select("user_id").eq("user_id", user_id)
        )
        payload: dict[str, Any] = {
            "user_id": user_id,
            "enabled": enabled,
            "squareoff_time": time,
            "days": days,
            "updated_at": datetime.now(UTC).isoformat(),
        }
        if existing:
            await async_safe_execute(
                supabase.table(SQUAREOFF_TABLE).update(payload).eq("user_id", user_id)
            )
        else:
            payload["created_at"] = datetime.now(UTC).isoformat()
            await async_safe_execute(supabase.table(SQUAREOFF_TABLE).insert(payload))

        self._set_cache(
            user_id, SquareoffConfigModel(enabled=enabled, time=time, days=days, user_id=user_id)
        )
        return {"message": "Squareoff config updated"}

    async def run_squareoff(self, user_id: str) -> dict:
        supabase = get_supabase()
        creds = await async_safe_single(
            supabase.table("broker_credentials")
            .select("broker")
            .eq("user_id", user_id)
            .eq("is_active", True)
        )
        if not creds:
            return {"message": "No active broker", "squareoff_count": 0}

        engine = ExecutionEngine(user_id, creds["broker"])
        await engine.start()
        try:
            positions = await engine.get_positions()
        finally:
            await engine.stop()

        intraday = [p for p in positions if p.product in ("INTRADAY", "MIS")]
        if not intraday:
            return {"message": "No intraday positions to square off", "squareoff_count": 0}

        results = []
        for pos in intraday:
            side = OrderSide.SELL if pos.quantity > 0 else OrderSide.BUY
            order = NormalizedOrder(
                symbol=pos.symbol,
                exchange=pos.exchange or Exchange.NSE,
                side=side,
                order_type=OrderType.MARKET,
                product=ProductType.INTRADAY,
                quantity=abs(pos.quantity),
                price=0,
                instrument_type=pos.instrument_type,
                strike_price=pos.strike_price,
                expiry_date=pos.expiry_date,
                option_type=pos.option_type,
                source="squareoff",
            )
            result = await execute_order(user_id, order, source="squareoff")
            results.append(result)

        return {
            "message": f"Squareoff executed for {len(intraday)} positions",
            "squareoff_count": len(results),
            "results": [r.model_dump() for r in results],
        }

    async def run_squareoff_for_user(self, user: UserProfile) -> None:
        """Scheduled square-off: closes the user's open intraday PAPER positions only.

        Delivery and carry-forward positions (CNC, NRML) are never closed. The user gets a
        notification instead, saying each one is still open going into the close.

        It used to read positions from the user's real broker account and send market
        exit orders there. The platform is paper-only until broker empanelment, and an
        unattended job must not act on a real account, so it now reads the paper book
        and sends paper exits. The manual `run_squareoff` (a user's own click) is
        unchanged.
        """
        from brokers.fyers_adapter import FyersAdapter
        from execution_engine import position_manager

        carry = [
            p for p in position_manager.get_positions(user.id, broker="paper")
            if p.is_open and not _is_intraday(p)
        ]
        if carry:
            await notify_open_carry_positions(user.id, carry)

        if AUTO_SQUAREOFF_GRACE_SECONDS:
            await asyncio.sleep(AUTO_SQUAREOFF_GRACE_SECONDS)

        positions = [
            p for p in position_manager.get_positions(user.id, broker="paper")
            if p.is_open and _is_intraday(p)
        ]
        if not positions:
            logger.info("Auto squareoff for %s: no open paper intraday positions", user.id)
            return

        for pos in positions:
            # Read it again: a strategy may have closed it while earlier exits were sent.
            current = position_manager.get_position(user.id, "paper", pos.symbol)
            if current is None or not current.is_open:
                continue
            pos = current
            inst = FyersAdapter._parse_instrument(pos.symbol)
            sym = pos.symbol.upper()
            exchange = Exchange.BSE if sym.startswith("BSE:") or "SENSEX" in sym or "BANKEX" in sym else Exchange.NSE
            order = NormalizedOrder(
                symbol=pos.symbol,
                exchange=exchange,
                side=OrderSide.SELL if pos.quantity > 0 else OrderSide.BUY,
                order_type=OrderType.MARKET,
                product=ProductType.INTRADAY,
                quantity=abs(pos.quantity),
                price=0,
                instrument_type=inst["instrument_type"],
                strike_price=inst["strike_price"],
                expiry_date=inst["expiry_date"],
                option_type=inst["option_type"],
                is_paper=True,
                source="squareoff",
            )
            result = await execute_order(user.id, order, source="squareoff")
            logger.info(
                "Auto squareoff (paper) %s %s x%d: %s %s",
                user.id, pos.symbol, abs(pos.quantity), result.status, result.message,
            )

    def start_scheduler(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._squareoff_loop())
            logger.info("Squareoff scheduler started")

    def stop_scheduler(self) -> None:
        if self._task:
            self._task.cancel()
            self._task = None
            logger.info("Squareoff scheduler stopped")

    async def _squareoff_loop(self) -> None:
        while True:
            try:
                supabase = get_supabase()
                now = datetime.now(IST)
                current_time = f"{now.hour:02d}:{now.minute:02d}"
                current_dow = now.weekday()
                today = now.strftime("%Y%m%d")

                configs = await async_safe_execute(
                    supabase.table(SQUAREOFF_TABLE).select("*").eq("enabled", True)
                )
                for row in (configs or []):
                    sq_time = row.get("squareoff_time", "15:20")
                    days = coerce_days(row.get("days"))
                    if current_dow not in days:
                        continue
                    if sq_time == current_time:
                        user_id = row["user_id"]
                        fire_key = f"{user_id}:{sq_time}:{today}"
                        if fire_key in self._fired:
                            continue
                        self._fired.add(fire_key)
                        cfg = SquareoffConfigModel(
                            enabled=True, time=sq_time, days=days, user_id=user_id,
                        )
                        self._set_cache(user_id, cfg)
                        try:
                            user = await get_user_by_id(user_id)
                            if user:
                                await self.run_squareoff_for_user(user)
                        except Exception as e:
                            logger.error("Auto squareoff failed for %s: %s", user_id, e)
                await self._maybe_settle_expired(now)
            except Exception as e:
                logger.error("Squareoff loop error: %s", e)
            await asyncio.sleep(30)

    async def _maybe_settle_expired(self, now: datetime) -> None:
        """Settle expired paper options once at startup and once after each close."""
        from application.services.expiry_settlement import SETTLE_AFTER, settle_expired_positions

        phase = "close" if now.time() >= SETTLE_AFTER else "start"
        fire_key = f"expiry:{now.strftime('%Y%m%d')}:{phase}"
        if fire_key in self._fired:
            return
        self._fired.add(fire_key)
        try:
            await settle_expired_positions(now)
        except Exception as e:
            logger.error("Expiry settlement failed: %s", e)

    def _set_cache(self, user_id: str, config: SquareoffConfigModel) -> None:
        self._cache[user_id] = config
