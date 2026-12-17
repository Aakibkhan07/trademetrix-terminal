import logging

from fastapi import APIRouter, Depends

from core.db import async_supabase, get_supabase
from core.deps import get_current_user
from core.models import UserProfile

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/track-record", tags=["track-record"])


@router.get("")
async def get_track_record(current_user: UserProfile = Depends(get_current_user)):
    """Backtest and paper results of every managed strategy, for the signed-in user."""
    from application.services.track_record import build_track_record
    from engine.buyer_strategy_runner import built_in_configs

    configs = await built_in_configs()
    sb = get_supabase()
    research_rows: list = []
    run_id = None
    try:
        latest = await async_supabase(
            lambda: sb.table("strategy_research_results").select("run_id,created_at")
            .order("created_at", desc=True).limit(1).execute()
        )
        first = (getattr(latest, "data", None) or [{}])[0]
        run_id = first.get("run_id")
        if run_id:
            res = await async_supabase(
                lambda: sb.table("strategy_research_results")
                .select("strategy_id,passed,is_trades,is_win_rate,is_return_pct,oos_trades,oos_win_rate,"
                        "oos_return_pct,oos_profit_factor,oos_max_dd_pct")
                .eq("run_id", run_id).execute()
            )
            research_rows = getattr(res, "data", None) or []
    except Exception as e:  # noqa: BLE001 - paper results still show without research
        logger.warning("Track record: research results unavailable: %s", e)

    orders: list = []
    try:
        res = await async_supabase(
            lambda: sb.table("orders")
            .select("symbol,side,quantity,filled_quantity,average_price,reason,source,created_at")
            .eq("user_id", current_user.id).eq("source", "strategy").eq("status", "FILLED")
            .order("created_at").limit(5000).execute()
        )
        orders = getattr(res, "data", None) or []
    except Exception as e:  # noqa: BLE001
        logger.warning("Track record: orders unavailable for %s: %s", current_user.id, e)

    return {
        "research_run": run_id,
        "strategies": build_track_record(configs, research_rows, orders),
    }
