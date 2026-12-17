"""Track record of the managed option-buying strategies: backtest and paper results.

What a customer sees on the Results page. Each strategy the runner starts (the built-in
set plus those promoted from research) gets:

- its latest research backtest, split into the in-sample period and the unseen
  (out-of-sample) period, read from ``strategy_research_results``. A built-in
  strategy ``B2-trend-rider`` is stored there as ``LIVE-B2-trend-rider``;
- its paper result on live prices for the signed-in user: closed round trips from
  that user's filled ``source='strategy'`` orders whose ``reason`` tag starts with
  the strategy id.

Nothing here is invented: a strategy with no research row or no closed trade shows
empty numbers, not zeros.
"""
from __future__ import annotations

from collections import defaultdict, deque
from typing import Any

BASE_NAMES = {
    "momentum_breakout_buyer": "Momentum Breakout",
    "trend_rider_buyer": "Trend Rider",
    "long_straddle": "Long Straddle",
    "hero_zero": "Hero Zero (expiry day)",
    "signal_option_buyer": "Signal Buyer",
}
SIGNAL_NAMES = {
    "smc_sniper": "SMC Sniper",
    "rsi_mean_reversion": "RSI Reversal",
    "trend_rider": "Trend Signal",
    "arbitrage_hunter": "Arbitrage Hunter",
    "macd_cross": "MACD Cross",
    "bollinger_bandit": "Bollinger Bandit",
    "vwap_band": "VWAP Band",
    "orb_pro": "Opening Range Breakout",
}


def display_name(strategy_id: str, cfg: dict) -> str:
    key = cfg.get("strategy_key", "")
    base = BASE_NAMES.get(key, key.replace("_", " ").title())
    if key == "signal_option_buyer":
        sig = cfg.get("signal_key", "")
        base = SIGNAL_NAMES.get(sig, sig.replace("_", " ").title() or base)
    sid = strategy_id.upper()
    variant = ""
    if sid.endswith("-RR3"):
        variant = " · 1:3"
    elif len(sid) > 2 and sid[-2] == "-" and sid[-1] in "ABC" and key != "signal_option_buyer":
        variant = f" · {sid[-1]}"
    return f"{base}{variant}"


def research_key(strategy_id: str) -> list[str]:
    """Ids the strategy may be stored under in research results."""
    return [strategy_id, f"LIVE-{strategy_id}"]


def round_trips(orders: list[dict]) -> list[float]:
    """P&L of each closed round trip, FIFO per symbol, in order of closing."""
    lots: dict[str, deque[list[float]]] = defaultdict(deque)
    closed: list[float] = []
    for o in orders:
        qty = int(o.get("filled_quantity") or o.get("quantity") or 0)
        price = float(o.get("average_price") or 0)
        if qty <= 0 or price <= 0:
            continue
        sym = o.get("symbol", "")
        side = str(o.get("side", "")).upper()
        sign = 1 if side == "BUY" else -1
        book = lots[sym]
        remaining = qty
        pnl = 0.0
        matched = 0
        while remaining and book and (book[0][0] > 0) != (sign > 0):
            open_qty, open_price = book[0]
            take = min(remaining, abs(int(open_qty)))
            pnl += take * (price - open_price) * (1 if open_qty > 0 else -1)
            matched += take
            remaining -= take
            left = abs(int(open_qty)) - take
            if left:
                book[0][0] = left if open_qty > 0 else -left
            else:
                book.popleft()
        if matched:
            closed.append(round(pnl, 2))
        if remaining:
            book.append([sign * remaining, price])
    return closed


def paper_summary(pnls: list[float]) -> dict[str, Any]:
    if not pnls:
        return {"trades": 0, "win_rate": None, "net_pnl": None, "best": None, "worst": None}
    wins = [p for p in pnls if p > 0]
    return {
        "trades": len(pnls),
        "win_rate": round(100 * len(wins) / len(pnls), 1),
        "net_pnl": round(sum(pnls), 2),
        "best": max(pnls),
        "worst": min(pnls),
    }


def owner_of(reason: str, strategy_ids: list[str]) -> str | None:
    """The strategy an order belongs to, from its tag ``<strategy_id>:...``."""
    head = (reason or "").split(":", 1)[0]
    return head if head in strategy_ids else None


def build_track_record(configs: dict[str, dict], research_rows: list[dict], orders: list[dict]) -> list[dict]:
    research = {r.get("strategy_id"): r for r in research_rows}
    ids = list(configs)
    by_strategy: dict[str, list[dict]] = defaultdict(list)
    for o in orders:
        sid = owner_of(o.get("reason") or "", ids)
        if sid:
            by_strategy[sid].append(o)

    out = []
    for sid, cfg in configs.items():
        row = next((research[k] for k in research_key(sid) if k in research), None)

        def _f(name: str) -> float | None:
            v = (row or {}).get(name)
            return float(v) if v not in (None, "") else None

        backtest = None
        if row:
            backtest = {
                "passed": bool(row.get("passed")),
                "in_sample": {"trades": row.get("is_trades"), "win_rate": _f("is_win_rate"), "return_pct": _f("is_return_pct")},
                "unseen": {
                    "trades": row.get("oos_trades"), "win_rate": _f("oos_win_rate"), "return_pct": _f("oos_return_pct"),
                    "profit_factor": _f("oos_profit_factor"), "max_drawdown_pct": _f("oos_max_dd_pct"),
                },
            }
        out.append({
            "strategy_id": sid,
            "name": display_name(sid, cfg),
            "index": cfg.get("index", ""),
            "stop_loss_pct": cfg.get("sl_pct"),
            "reward_risk": cfg.get("rr_target"),
            "trailing_stop": bool(cfg.get("trail_giveback_pct")),
            "backtest": backtest,
            "paper": paper_summary(round_trips(sorted(by_strategy.get(sid, []), key=lambda o: o.get("created_at") or ""))),
        })

    def _rank(item: dict) -> tuple:
        bt = item["backtest"] or {}
        ret = ((bt.get("unseen") or {}).get("return_pct"))
        return (0 if bt.get("passed") else 1, -(ret if ret is not None else -1e9))

    out.sort(key=_rank)
    return out
