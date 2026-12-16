"""Strategy research: backtest many option-buying strategies and keep the ones that hold up.

Each candidate is tested twice on real 5-minute index candles: on the first two
thirds of the period (in-sample) and again, untouched, on the last third
(out-of-sample). A strategy passes only if it makes money in both, with a
profit factor of at least 1.2 and enough trades to mean something. Picking
winners on the same days they were measured on would only find luck.

Option premiums are estimated (Black-Scholes from the index and India VIX), and
brokerage and slippage are not deducted, so a pass is a shortlist for paper
trading, not a promise.
"""
from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import datetime
from typing import Any

from core.models import Candle

logger = logging.getLogger(__name__)

SIGNAL_KEYS: tuple[str, ...] = (
    "trend_rider", "macd_cross", "bollinger_bandit", "rsi_mean_reversion", "orb_pro",
    "smc_sniper", "intraday_momentum", "mean_reversion_pro", "breakout_scanner",
    "arbitrage_hunter",
)
INDICES: tuple[str, ...] = ("NIFTY", "SENSEX")
RESEARCH_DAYS = 60
MIN_PF = 1.2
MIN_TRADES_IS = 5
MIN_TRADES_OOS = 3

_BASE = {
    "capital": 100000.0, "risk_per_trade_pct": 1.0, "max_outlay_pct": 10.0,
    "rr_min": 2.0, "rr_max": 5.0, "trail_giveback_pct": 25.0, "itm_offset_steps": 0,
}


def _short(index: str) -> str:
    return "N" if index == "NIFTY" else "S"


def research_grid() -> list[dict[str, Any]]:
    """The 50 candidates: 30 signal-driven option buyers and 20 variants of the four buyer families."""
    grid: list[dict[str, Any]] = []

    def add(sid: str, key: str, index: str, **params: Any) -> None:
        grid.append({"strategy_id": sid, "strategy_key": key, "index": index,
                     "params": {**_BASE, **params}})

    for idx in INDICES:
        for sk in SIGNAL_KEYS:
            add(f"SIG-{sk}-{_short(idx)}", "signal_option_buyer", idx,
                signal_key=sk, sl_pct=15.0, rr_target=2.0, time_stop_min=45)
    for idx in INDICES:
        for sk in ("trend_rider", "macd_cross", "orb_pro", "intraday_momentum", "breakout_scanner"):
            add(f"SIG-{sk}-{_short(idx)}-rr3", "signal_option_buyer", idx,
                signal_key=sk, sl_pct=12.0, rr_target=3.0, trail_giveback_pct=20.0, time_stop_min=60)
    for idx in INDICES:
        s = _short(idx)
        add(f"TRB-{s}-a", "trend_rider_buyer", idx, sl_pct=10.0, rr_target=2.5, time_stop_min=40)
        add(f"TRB-{s}-b", "trend_rider_buyer", idx, sl_pct=15.0, rr_target=3.0, trail_giveback_pct=20.0, time_stop_min=60)
        add(f"TRB-{s}-c", "trend_rider_buyer", idx, sl_pct=8.0, rr_target=2.0, trail_giveback_pct=30.0, time_stop_min=30)
        add(f"MOM-{s}-a", "momentum_breakout_buyer", idx, sl_pct=15.0, rr_target=2.5, vol_mult=1.5, time_stop_min=45)
        add(f"MOM-{s}-b", "momentum_breakout_buyer", idx, sl_pct=10.0, rr_target=3.0, vol_mult=2.0, time_stop_min=30)
        add(f"MOM-{s}-c", "momentum_breakout_buyer", idx, sl_pct=12.0, rr_target=2.0, vol_mult=1.2, time_stop_min=60)
        add(f"STR-{s}-a", "long_straddle", idx, time_stop_min=60, combined_loss_pct=15, leg_target_multiple=1.5)
        add(f"STR-{s}-b", "long_straddle", idx, time_stop_min=30, combined_loss_pct=8, leg_target_multiple=1.2)
        add(f"HZ-{s}-a", "hero_zero", idx, sl_pct=30.0, rr_target=3.0)
        add(f"HZ-{s}-b", "hero_zero", idx, sl_pct=50.0, rr_target=5.0)
    return grid


def live_candidates() -> list[dict[str, Any]]:
    """The strategies already running in paper, so they face the same test as the new ones."""
    from engine.buyer_strategy_runner import AUTO_CONFIGS

    skip = {"strategy_id", "strategy_key", "index", "user_id", "backtest_mode"}
    return [
        {"strategy_id": f"LIVE-{sid}", "strategy_key": cfg["strategy_key"], "index": cfg.get("index", "NIFTY"),
         "params": {k: v for k, v in cfg.items() if k not in skip}}
        for sid, cfg in AUTO_CONFIGS.items()
    ]


def _metrics(res: dict) -> dict[str, float]:
    trades = [t for t in res.get("trades", []) if t.get("side") == "BUY"]
    wins = sum(float(t.get("pnl") or 0) for t in trades if (t.get("pnl") or 0) > 0)
    losses = -sum(float(t.get("pnl") or 0) for t in trades if (t.get("pnl") or 0) < 0)
    pf = round(wins / losses, 2) if losses > 0 else (99.0 if wins > 0 else 0.0)
    peak, max_dd = None, 0.0
    for pt in res.get("equity_curve") or res.get("equity") or []:
        eq = float(pt.get("capital") or pt.get("equity") or 0) if isinstance(pt, dict) else float(pt)
        if eq <= 0:
            continue
        peak = eq if peak is None else max(peak, eq)
        max_dd = max(max_dd, (peak - eq) / peak * 100 if peak else 0.0)
    return {
        "trades": len(trades),
        "win_rate": float(res.get("win_rate") or 0),
        "return_pct": float(res.get("return_pct") or 0),
        "profit_factor": pf,
        "max_dd_pct": round(max_dd, 2),
    }


def passes(is_m: dict, oos_m: dict) -> bool:
    return (
        is_m["trades"] >= MIN_TRADES_IS and oos_m["trades"] >= MIN_TRADES_OOS
        and is_m["return_pct"] > 0 and oos_m["return_pct"] > 0
        and is_m["profit_factor"] >= MIN_PF and oos_m["profit_factor"] >= MIN_PF
    )


def split_by_days(candles: list[Candle], in_sample_share: float = 2 / 3) -> tuple[list[Candle], list[Candle]]:
    from strategies.buyer_base import _candle_ist_datetime

    days = sorted({_candle_ist_datetime(c).date() for c in candles})
    if len(days) < 3:
        return candles, []
    cut = days[max(1, int(len(days) * in_sample_share)) - 1]
    first = [c for c in candles if _candle_ist_datetime(c).date() <= cut]
    second = [c for c in candles if _candle_ist_datetime(c).date() > cut]
    return first, second


async def _run_one(cand: dict, candles: list[Candle], vix: dict, user_id: str) -> dict:
    from strategies.buyer_backtest import BuyerBacktestEngine

    cfg = {**cand["params"], "strategy_id": f"rs_{cand['strategy_id']}", "user_id": user_id,
           "index": cand["index"]}
    engine = BuyerBacktestEngine(cand["strategy_key"], cfg, cfg["capital"], vix_closes=vix)
    return await engine.run(list(candles))


_state: dict[str, Any] = {"running": False, "run_id": None, "done": 0, "total": 0, "error": None}


def research_status() -> dict:
    return dict(_state)


async def run_research(user_id: str) -> str:
    """Runs every candidate and stores one row per candidate. Returns the run id."""
    from application.services.buyer_strategy_service import _india_vix_closes
    from core.db import async_supabase, get_supabase
    from engine.backtest import fetch_historical_data

    run_id = datetime.utcnow().strftime("%Y%m%d%H%M") + "-" + uuid.uuid4().hex[:6]
    grid = research_grid() + live_candidates()
    _state.update(running=True, run_id=run_id, done=0, total=len(grid), error=None)
    try:
        data: dict[str, tuple[list[Candle], list[Candle]]] = {}
        for idx in INDICES:
            rows = await fetch_historical_data(
                symbol=idx, exchange="BSE" if idx == "SENSEX" else "NSE",
                interval="5m", days=RESEARCH_DAYS, user_id=user_id,
            )
            candles = [c if isinstance(c, Candle) else Candle(**c) for c in rows or []]
            data[idx] = split_by_days(candles)
        vix = await _india_vix_closes(RESEARCH_DAYS, user_id)

        for cand in grid:
            is_c, oos_c = data[cand["index"]]
            try:
                is_m = _metrics(await _run_one(cand, is_c, vix, user_id)) if is_c else _metrics({})
                oos_m = _metrics(await _run_one(cand, oos_c, vix, user_id)) if oos_c else _metrics({})
                row = {
                    "run_id": run_id, "strategy_id": cand["strategy_id"],
                    "strategy_key": cand["strategy_key"], "index": cand["index"],
                    "params": cand["params"],
                    **{f"is_{k}": v for k, v in is_m.items()},
                    **{f"oos_{k}": v for k, v in oos_m.items()},
                    "passed": passes(is_m, oos_m),
                }
                await async_supabase(
                    lambda r=row: get_supabase().table("strategy_research_results").insert(r).execute()
                )
            except Exception as e:  # noqa: BLE001 - one failing candidate must not stop the run
                logger.warning("Research candidate %s failed: %s", cand["strategy_id"], e)
            _state["done"] += 1
            await asyncio.sleep(0)  # let the server answer requests between runs
        logger.info("Strategy research %s finished: %d candidates", run_id, len(grid))
    except Exception as e:  # noqa: BLE001
        logger.exception("Strategy research %s failed", run_id)
        _state["error"] = str(e)
    finally:
        _state["running"] = False
    return run_id
