import logging
from typing import Any, cast

from core.capabilities import Capabilities
from core.db import async_supabase, get_supabase
from core.models import CreateUserStrategyRequest, DeployStrategyRequest, UpdateUserStrategyRequest, UserProfile, UserStrategy, UserStrategyLeg, normalize_user_strategy_row
from core.safe_query import async_safe_execute, async_safe_single
from engine.gate import execute_order
from engine.strategy_compiler import compile_user_strategy, validate_user_strategy

logger = logging.getLogger(__name__)

_CONFIG_FIELDS = ("entry_time", "overall_sl_type", "overall_sl_value", "overall_target_type", "overall_target_value")


async def _resolve_market_data(index_symbol: str, user_id: str, expiry: str = "") -> tuple[float, dict]:
    """Real spot price and option chain for an index, or a clear error.

    This used to fall back to a spot of 24000 for every index (so a SENSEX strategy
    was struck around 24000) and to a chain where every strike cost 1.0. A paper
    trade is only useful if it is placed on the contract a live trade would use, so
    the spot must be real; the chain is real when a source has it, and otherwise
    carries strikes only, which ATM-offset legs need and premium legs refuse.
    """
    from engine.strategy_compiler import STRIKE_INTERVALS
    from market.fyers_symbols import INDEX_SPOT
    from market.historical import historical_engine
    from market.live_quotes import live_ltps

    index = (index_symbol or "").upper()
    spot = 0.0
    spot_symbol = INDEX_SPOT.get(index)
    if spot_symbol:
        try:
            spot = float((await live_ltps([spot_symbol], user_id=user_id)).get(spot_symbol) or 0.0)
        except Exception as exc:  # noqa: BLE001 - try the next source
            logger.warning("Live spot lookup failed for %s: %s", index, exc)
    if spot <= 0:
        try:
            candles = await historical_engine.get_historical(
                symbol=index_symbol, interval="1m", days=1, user_id=user_id,
            )
            closes = [float(c.get("close", 0)) for c in (candles or []) if c.get("close")]
            spot = closes[-1] if closes else 0.0
        except Exception as exc:  # noqa: BLE001
            logger.warning("Historical spot lookup failed for %s: %s", index, exc)
            spot = 0.0
    if spot <= 0:
        raise ValueError(
            f"Live price for {index} is not available right now. Connect Fyers in Brokers "
            "and deploy again (during market hours the price comes from the live feed)."
        )

    strikes_data: list[dict] = []
    held_expiry = ""
    try:
        from market.option_chain import option_chain_engine
        chain = await option_chain_engine.get_option_chain(index, expiry)
        held_expiry = str((chain or {}).get("expiry") or "").upper()
        for row in (chain or {}).get("optionChain", []) or []:
            strike = float(row.get("strike") or 0)
            if strike <= 0:
                continue
            entry: dict = {"strike": strike}
            for side, key in (("CE", "call"), ("PE", "put")):
                leg = row.get(key) or {}
                quote: dict = {}
                if float(leg.get("ltp") or 0) > 0:
                    quote["ltp"] = float(leg["ltp"])
                if leg.get("delta"):
                    quote["delta"] = float(leg["delta"])
                entry[side] = quote
            strikes_data.append(entry)
    except Exception as exc:  # noqa: BLE001 - fall back to strikes only
        logger.warning("Option chain lookup failed for %s: %s", index, exc)

    if not strikes_data:
        interval = STRIKE_INTERVALS.get(index, 50)
        atm_strike = round(spot / interval) * interval
        strikes_data = [{"strike": atm_strike + offset * interval, "CE": {}, "PE": {}}
                        for offset in range(-10, 11)]
        return spot, {"strikes": strikes_data}
    # The expiry these prices belong to, so the compiler can refuse a premium/delta leg
    # on another expiry instead of picking its strike from the wrong series.
    return spot, {"strikes": strikes_data, "expiry": held_expiry}


def _price_rule_expiry(strategy: UserStrategy) -> str:
    """The expiry (DDMON) whose prices the premium/delta legs need, or "" for the nearest.

    Only one chain is fetched per deploy. When every price-rule leg is on the same expiry,
    that expiry is requested; otherwise the nearest is fetched and the compiler refuses the
    legs it does not cover.
    """
    from core.models import LegSegment, StrikeCriteria
    from engine.strategy_compiler import resolve_expiry_date
    rules = (StrikeCriteria.premium_closest, StrikeCriteria.premium_range, StrikeCriteria.delta)
    wanted = {
        resolve_expiry_date(leg, strategy.index_symbol).strftime("%d%b").upper()
        for leg in strategy.legs
        if leg.segment == LegSegment.options and leg.strike_criteria in rules
    }
    return wanted.pop() if len(wanted) == 1 else ""


class StrategyService:
    async def list_strategies(self, user_id: str, status_filter: str | None = None) -> list[dict]:
        supabase = get_supabase()
        query = supabase.table("user_strategies").select("*").eq("user_id", user_id)
        if status_filter:
            query = query.eq("status", status_filter)
        data = await async_safe_execute(query.order("created_at", desc=True))
        return cast(list[dict], [self._row_to_strategy(row) for row in (data or [])])

    async def create_strategy(self, req: CreateUserStrategyRequest, user: UserProfile, caps: Capabilities) -> dict:
        supabase = get_supabase()
        if user.role != "super_admin":
            existing = await async_safe_execute(
                supabase.table("user_strategies").select("id").eq("user_id", user.id).neq("status", "draft")
            )
            if existing and len(existing) >= caps.max_active_strategies:
                raise ValueError(f"Your plan allows a maximum of {caps.max_active_strategies} active strategies.")

        strategy = UserStrategy(
            user_id=user.id, name=req.name, strategy_type=req.strategy_type,
            index_symbol=req.index_symbol, underlying_from=req.underlying_from,
            entry_time=req.entry_time, exit_time=req.exit_time,
            days_of_week=req.days_of_week,
            overall_sl_type=req.overall_sl_type, overall_sl_value=req.overall_sl_value,
            overall_target_type=req.overall_target_type, overall_target_value=req.overall_target_value,
            legs=req.legs,
        )
        validate_user_strategy(strategy)

        strategy_data = strategy.model_dump(exclude={"id", "legs", "created_at", "updated_at", *_CONFIG_FIELDS})
        strategy_data["user_id"] = user.id
        strategy_data["days_of_week"] = f"{{{','.join(str(d) for d in (req.days_of_week or [1,2,3,4,5]))}}}"
        strategy_data["config"] = {f: getattr(strategy, f) for f in _CONFIG_FIELDS if getattr(strategy, f) is not None}

        result = await async_supabase(lambda: supabase.table("user_strategies").insert(strategy_data).execute())
        if not result or not result.data:
            raise ValueError("Failed to create strategy")

        strategy_id = cast(dict[str, Any], result.data[0])["id"]
        legs_data = [leg.model_dump(exclude_none=True) for leg in req.legs]
        await async_supabase(
            lambda: supabase.table("user_strategies").update({"legs": legs_data}).eq("id", strategy_id).execute()
        )

        return {"id": strategy_id, "message": "Strategy created"}

    async def get_strategy(self, user_id: str, strategy_id: str) -> UserStrategy:
        supabase = get_supabase()
        try:
            row = await async_safe_single(
                supabase.table("user_strategies").select("*")
                .eq("id", strategy_id).eq("user_id", user_id)
            )
            if not row:
                rows = await async_safe_execute(
                    supabase.table("user_strategies").select("*")
                    .eq("id", strategy_id).eq("user_id", user_id).limit(1)
                )
                if rows and len(rows) > 0:
                    row = rows[0]
            if not row:
                raise ValueError("Strategy not found")
            return self._row_to_strategy(row)
        except ValueError:
            raise
        except Exception as e:
            logger.warning("get_strategy query failed: %s", e)
            raise ValueError("Strategy not found")

    async def update_strategy(self, user_id: str, strategy_id: str, req: UpdateUserStrategyRequest) -> None:
        supabase = get_supabase()
        row = await async_safe_single(supabase.table("user_strategies").select("id, config").eq("id", strategy_id).eq("user_id", user_id))
        if not row:
            raise ValueError("Strategy not found")

        updates = {}
        config_updates = {}
        for field in ("name", "status", "strategy_type", "index_symbol", "underlying_from", "exit_time"):
            val = getattr(req, field, None)
            if val is not None:
                updates[field] = val
        for field in _CONFIG_FIELDS:
            val = getattr(req, field, None)
            if val is not None:
                config_updates[field] = val
        if config_updates:
            updates["config"] = {**(row.get("config") or {}), **config_updates}
        if req.days_of_week is not None:
            updates["days_of_week"] = f"{{{','.join(str(d) for d in req.days_of_week)}}}"

        if updates:
            await async_supabase(lambda: supabase.table("user_strategies").update(updates).eq("id", strategy_id).execute())

        if req.legs is not None:
            await async_supabase(
                lambda: supabase.table("user_strategies").update({"legs": [leg.model_dump(exclude_none=True) for leg in req.legs]})
                .eq("id", strategy_id).execute()
            )

    async def delete_strategy(self, user_id: str, strategy_id: str) -> None:
        await async_supabase(lambda: get_supabase().table("user_strategies").delete().eq("id", strategy_id).eq("user_id", user_id).execute())

    async def get_strategy_activity(self, user_id: str, strategy_id: str) -> dict:
        supabase = get_supabase()
        rows = await async_safe_execute(
            supabase.table("audit_log").select("*")
            .eq("user_id", user_id).order("created_at", desc=True).limit(50)
        ) or []
        filtered = [
            r for r in rows
            if r.get("resource") == f"strategy/{strategy_id}"
            or (r.get("resource") == "order" and r.get("strategy_id") == strategy_id)
        ]
        return {"activity": filtered}

    async def deploy_strategy(self, user_id: str, strategy_id: str, req: DeployStrategyRequest, user: UserProfile, caps: Capabilities) -> dict:
        mode = req.mode.upper()
        if mode not in ("PAPER", "LIVE"):
            raise ValueError("mode must be 'PAPER' or 'LIVE'")

        supabase = get_supabase()
        if user.role != "super_admin":
            existing = await async_safe_execute(
                supabase.table("user_strategies").select("id").eq("user_id", user.id).neq("status", "draft")
            )
            if existing and len(existing) >= caps.max_active_strategies:
                raise ValueError(f"Your plan allows a maximum of {caps.max_active_strategies} active strategies.")

        strategy = await self.get_strategy(user_id, strategy_id)
        validate_user_strategy(strategy)

        if mode == "LIVE":
            from risk.riskguard import RiskGuard
            rg = RiskGuard(user_id)
            if not await rg.get_live_status():
                raise ValueError("LIVE mode not enabled. Enable it first via POST /risk/live/enable with confirm=true.")

        spot_price, option_chain = await _resolve_market_data(
            strategy.index_symbol, user_id, _price_rule_expiry(strategy))
        plan = compile_user_strategy(strategy, spot_price=spot_price, option_chain=option_chain)

        results = []
        for i, order in enumerate(plan.orders):
            try:
                if mode == "PAPER":
                    from paper.paper_broker import PaperBroker
                    pb = PaperBroker(user_id)
                    await pb.connect()
                    result = await pb.place_order(order)
                else:
                    result = await execute_order(user_id=user_id, order=order, source="user_strategy")
                results.append({
                    "leg_order": plan.legs[i].leg_order if i < len(plan.legs) else i + 1,
                    "symbol": order.symbol, "side": order.side.value,
                    "quantity": order.quantity, "success": result.success,
                    "status": result.status, "message": result.message,
                    "broker_order_id": result.broker_order_id,
                })
            except Exception as e:
                logger.exception("Deploy leg %d failed: %s", i, e)
                results.append({
                    "leg_order": plan.legs[i].leg_order if i < len(plan.legs) else i + 1,
                    "symbol": order.symbol, "side": order.side.value,
                    "quantity": order.quantity, "success": False,
                    "status": "error", "message": str(e),
                })

        if all(r["success"] for r in results):
            await async_supabase(lambda: supabase.table("user_strategies").update({"status": "active"}).eq("id", strategy_id).execute())

        return {"strategy_id": strategy_id, "mode": mode, "results": results}

    def _row_to_strategy(self, row: dict) -> UserStrategy:
        legs_data = row.pop("legs", []) or []
        data = normalize_user_strategy_row(row)
        strategy = UserStrategy(**data)
        parsed_legs = []
        for leg in sorted(legs_data, key=lambda x: x.get("leg_order", 0)):
            leg_data = {k: v for k, v in leg.items() if v is not None}
            if not leg_data.get("option_type"):
                leg_data["option_type"] = None
            if not leg_data.get("leg_sl_type"):
                leg_data.pop("leg_sl_type", None)
                leg_data.pop("leg_sl_value", None)
            if not leg_data.get("leg_target_type"):
                leg_data.pop("leg_target_type", None)
                leg_data.pop("leg_target_value", None)
            if not leg_data.get("trailing_sl_type"):
                leg_data.pop("trailing_sl_type", None)
                leg_data.pop("trailing_sl_value", None)
            if not leg_data.get("trailing_activation"):
                leg_data.pop("trailing_activation", None)
            if not leg_data.get("reentry_mode"):
                leg_data.pop("reentry_mode", None)
            parsed_legs.append(UserStrategyLeg(**leg_data))
        strategy.legs = parsed_legs
        return strategy
