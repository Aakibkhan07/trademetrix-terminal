"""Base class for options-buying strategies.

Implements common buyer mechanics:
- Premium-based position sizing (risk% + outlay cap)
- ATM/ITM strike selection
- Premium SL, R-multiple target, breakeven arm, peak-trailing
- Theta time-stop (mandatory for all buyer strategies)
- IV gate (skip high IV entries)
- State persistence to Redis
"""
from __future__ import annotations

import logging
import math
from abc import abstractmethod
from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone
from enum import Enum
from typing import Optional

from core.cache import cache
from core.models import (
    Candle,
    Exchange,
    InstrumentType,
    NormalizedOrder,
    OrderSide,
    OrderType,
    ProductType,
)
from core.notifications import send_telegram_alert
from engine.gate import execute_order as gate_execute_order
from engine.gate import generate_client_order_id
from market.instrument_service import instrument_service
from risk.riskguard import RiskGuard
from strategies.base import BaseStrategy, SignalResult

logger = logging.getLogger(__name__)

#: (user_id, symbol) -> strategy_id holding that open paper position. Two strategies
#: with the same logic (a built-in Trend Rider and its research copy) fired on the
#: same candle and bought the same option twice for every account.
_OPEN_HOLDER: dict[tuple[str, str], str] = {}


def _claim(user_id: str, symbol: str, strategy_id: str) -> bool:
    """True when ``strategy_id`` may open ``symbol`` for ``user_id``."""
    holder = _OPEN_HOLDER.get((user_id, symbol))
    return holder is None or holder == strategy_id


def _norm_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def _option_delta(S: float, K: float, T: float, r: float, sigma: float, cepe: str) -> float:
    if T <= 0 or sigma <= 0.001:
        return 0.5 if cepe == "CE" else -0.5
    d1 = (math.log(S / K) + (r + 0.5 * sigma * sigma) * T) / (sigma * math.sqrt(T))
    nd1 = _norm_cdf(d1)
    return nd1 if cepe == "CE" else nd1 - 1.0


@dataclass
class BuyerConfig:
    strategy_id: str = ""
    user_id: str = ""
    index: str = "NIFTY"
    capital: float = 0.0
    or_start: time = time(9, 15)
    or_end: time = time(9, 30)
    last_entry: time = time(14, 30)
    #: IST. Was 15:40, after the 15:30 close: no candle arrives then, so open positions
    #: were never squared off by the strategy. 15:20 is the platform's intraday cut-off (Aakib, Dec 16).
    square_off: time = time(15, 20)
    vol_mult: float = 1.5
    vol_lookback: int = 20
    itm_offset_steps: int = 0
    target_delta: float = 0.0
    risk_per_trade_pct: float = 1.0
    max_outlay_pct: float = 10.0
    sl_pct: float = 30.0
    rr_target: float = 1.5
    rr_min: float = 2.0
    rr_max: float = 5.0
    analysis_interval: str = "15m"
    execution_interval: str = "5m"
    trail_giveback_pct: float = 25.0
    use_15m_analysis: bool = True
    use_5m_execution: bool = True
    time_stop_min: int = 30
    time_stop_min_R: float = 0.5
    max_trades_per_day: int = 2
    backtest_mode: bool = False
    backtest_initial_capital: float = 100000.0

    @classmethod
    def from_dict(cls, d: dict) -> BuyerConfig:
        clean = {k: v for k, v in d.items() if k in cls.__dataclass_fields__}
        return cls(**clean)


#: India Standard Time. Every session time in BuyerConfig (or_start, or_end, last_entry,
#: square_off) is an IST wall-clock time.
IST = timezone(timedelta(hours=5, minutes=30))


def _candle_ist_datetime(candle) -> datetime:
    ts = candle.timestamp
    if isinstance(ts, str):
        ts = datetime.fromisoformat(ts)
    if ts.tzinfo is not None:
        ts = ts.astimezone(IST)
    return ts


def candle_ist_time(candle) -> time:
    """The candle's start time as IST wall-clock time.

    Live candles come from `CandleAggregator` with UTC timestamps. Reading
    `candle.timestamp.time()` straight compared 09:15 UTC with the IST session times, so
    in market hours the opening range never closed (every candle was before 09:30 "UTC"),
    entries were judged against the wrong clock and the 15:40 square-off could never come
    (it would be 21:10 IST). Aware timestamps are converted; naive ones are already market
    time (backtests and tests build them that way) and are used as they are.
    """
    return _candle_ist_datetime(candle).time()


class Phase(str, Enum):
    BUILDING_OR = "building_or"
    ARMED = "armed"
    IN_TRADE = "in_trade"
    DONE = "done"


class BuyerBase(BaseStrategy):
    name = "buyer_base"
    description = "Base class for options-buying strategies"

    def __init__(self, config: dict | None = None):
        super().__init__(config or {})
        self.bc = BuyerConfig.from_dict(config or {})
        self.phase = Phase.BUILDING_OR
        self.or_high = 0.0
        self.or_low = float("inf")
        self.vols: list[float] = []
        self.trades_today = 0
        self.traded_dirs: set[str] = set()
        # Resolved from the authoritative instrument master in on_start(). None means
        # "not resolved" -- it was 0, which is falsy in the same places but reads like
        # a real contract size and silently flowed into sizing arithmetic.
        self.lot_size: int | None = None
        self.step = 0
        self.pos: Optional[dict] = None
        self._riskguard: Optional[RiskGuard] = None
        self._today_str = ""
        self._backtest_trades: list[dict] = []
        self._backtest_equity: list[dict] = []
        self._backtest_capital = self.bc.backtest_initial_capital
        #: Set by the backtest engine: prices options from the replayed index and VIX
        #: instead of today's live option chain. See strategies/backtest_pricing.py.
        self._bt_instr = None
        self._five_buffer: list[Candle] = []
        self._last_rr: float = 3.0
        #: Users who copied each open entry of this strategy, by option symbol. An exit
        #: closes the copies of exactly the users who took the entry, so a user
        #: assigned mid-trade never gets a sell with nothing to sell.
        self._mirror_book: dict[str, list[str]] = {}
        #: Symbols whose entry paper order was actually filled for the owner. An exit is
        #: sent only for these, so a failed or lost entry never turns into a naked short.
        self._owner_open: list[str] = []

    @property
    def riskguard(self) -> Optional[RiskGuard]:
        if self._riskguard is None and self.bc.user_id:
            self._riskguard = RiskGuard(self.bc.user_id)
        return self._riskguard

    async def _send_radar_alert(self, detail: str) -> None:
        if self.bc.backtest_mode:
            return
        await send_telegram_alert(
            f"📡 <b>Radar — {self.name}</b>\n{self.bc.strategy_id}\n{detail}"
        )

    async def _is_kill_switched(self) -> bool:
        # A replay of history has no kill switch; asking the database on every candle
        # made a 10-day backtest take minutes and time out in the browser.
        if self.bc.backtest_mode:
            return False
        rg = self.riskguard
        if rg:
            return await rg.get_kill_switch_status()
        return False

    async def on_start(self) -> None:
        self.lot_size = self._instr.lot_size(self.bc.index)
        self.step = self._instr.strike_step(self.bc.index)
        if not self.lot_size:
            # No authoritative lot size for this underlying, so every quantity this
            # strategy could produce would be a guess at a contract size. Stay out of
            # the market rather than size on an assumption; the gate would block the
            # order anyway, and reaching that point means building an OR all day for
            # nothing.
            logger.error(
                "Buyer strategy %s cannot start: no authoritative lot size for %r. "
                "Refusing to size positions without contract metadata.",
                self.bc.strategy_id or self.name, self.bc.index,
            )
            self.phase = Phase.DONE
            return
        self._today_str = datetime.now(IST).strftime("%Y%m%d")
        cached = await cache.get(f"buyer:{self.bc.strategy_id}:{self._today_str}")
        if cached:
            self.from_state(cached)
            logger.info(
                "Restored state for %s: phase=%s pos=%s",
                self.bc.strategy_id, self.phase, self.pos is not None,
            )

    async def on_stop(self) -> None:
        await self._persist()

    async def on_tick(self, tick) -> Optional[SignalResult]:
        return None

    def _aggregate_5m_to_15m(self, candles: list[Candle]) -> Candle:
        if not candles:
            raise ValueError("No candles to aggregate")
        first, last = candles[0], candles[-1]
        agg = Candle(
            symbol=first.symbol,
            exchange=first.exchange,
            interval="15m",
            open=first.open,
            high=max(c.high for c in candles),
            low=min(c.low for c in candles),
            close=last.close,
            volume=sum(c.volume for c in candles),
            timestamp=last.timestamp,
            oi=getattr(last, "oi", 0),
        )
        return agg

    def _roll_day_if_needed(self, candle: Candle) -> None:
        """Start a fresh session when a candle from a new IST day arrives.

        The runner keeps one instance for as long as the process lives, and backtests feed
        many days through one instance. Nothing reset the day, so after the first session
        the opening range, the trade count and the phase (often DONE) carried over and the
        strategy never traded again.
        """
        day = _candle_ist_datetime(candle).strftime("%Y%m%d")
        if not self._today_str:
            self._today_str = day
            return
        if day == self._today_str:
            return
        self._today_str = day
        self.or_high = 0.0
        self.or_low = float("inf")
        self.trades_today = 0
        self.traded_dirs = set()
        self._five_buffer = []
        if self.pos is None and self.phase != Phase.IN_TRADE:
            self.phase = Phase.BUILDING_OR
        logger.info("%s: new session %s", self.bc.strategy_id or self.name, day)

    @property
    def _instr(self):
        """Instrument lookups: the live service, or the backtest pricer while replaying."""
        return self._bt_instr if self._bt_instr is not None else instrument_service

    async def on_candle(self, candle: Candle) -> Optional[SignalResult]:
        self._roll_day_if_needed(candle)
        # Backtest trades are stamped with the candle's market time. They used the wall
        # clock, so every trade in a report showed the moment the backtest was run.
        self._bt_candle_ts = _candle_ist_datetime(candle)
        if self._bt_instr is not None:
            self._bt_instr.set_clock(self._bt_candle_ts, float(candle.close))
        interval = getattr(candle, "interval", "") or ""
        if self.bc.use_5m_execution and interval == "5m":
            if self.phase == Phase.IN_TRADE:
                if candle_ist_time(candle) >= self.bc.square_off:
                    # In-trade 5m candles skipped `_on_15m`, which is where the
                    # square-off lives, so an open position could run past it.
                    return await self._on_15m(candle)
                await self._manage(candle)
                await self._persist()
                return None
            self._five_buffer.append(candle)
            if len(self._five_buffer) < 3:
                self.vols.append(candle.volume)
                self.vols = self.vols[-self.bc.vol_lookback:]
                await self._persist()
                return None
            agg = self._aggregate_5m_to_15m(self._five_buffer)
            self._five_buffer = []
            return await self._on_15m(agg)
        if self.bc.use_15m_analysis and interval == "15m":
            return await self._on_15m(candle)
        if self.bc.use_15m_analysis and self.bc.use_5m_execution and interval not in ("5m", "15m"):
            return await self._on_15m(candle)
        return await self._on_15m(candle)

    @abstractmethod
    async def _on_15m(self, candle: Candle) -> Optional[SignalResult]:
        ...

    async def warm_up(self, candles: list[Candle]) -> int:
        """Load completed 15-minute index candles from before this start into the
        strategy's indicator history, without trading on them.

        A backtest feeds candles across days without a break, so indicators that need
        hours of history are ready at the open. A live start begins empty, and every
        restart empties it again, so a strategy needing 22 candles could not trade on
        the day it started. Subclasses that keep indicator history override this.
        Returns how many candles were taken in.
        """
        return 0

    # ---------- shared helpers ----------

    async def _check_iv_gate(self) -> bool:
        pct = self._instr.iv_percentile(self.bc.index)
        if pct is not None and pct > 85:
            logger.info("IV gate skip for %s: percentile=%.1f", self.bc.strategy_id, pct)
            return True
        return False

    async def _resolve_strike(self, spot: float, cepe: str) -> float:
        if self.bc.target_delta > 0:
            return await self._resolve_strike_by_delta(spot, cepe)
        if self.step <= 0:
            raise ValueError(f"Invalid strike step ({self.step}) for index {self.bc.index}")
        atm = round(spot / self.step) * self.step
        offset = self.bc.itm_offset_steps * self.step
        return (atm - offset) if cepe == "CE" else (atm + offset)

    async def _resolve_strike_by_delta(self, spot: float, cepe: str) -> float:
        target = self.bc.target_delta if cepe == "CE" else -self.bc.target_delta
        strikes = await self._instr.strikes(self.bc.index)
        if not strikes:
            atm = round(spot / self.step) * self.step
            offset = self.bc.itm_offset_steps * self.step
            return (atm - offset) if cepe == "CE" else (atm + offset)
        expiry = await self._instr.nearest_weekly_expiry(self.bc.index)
        days = await self._instr.days_to_expiry(self.bc.index, expiry)
        T = max(days, 1) / 365.0
        sigma = self._instr.iv_percentile(self.bc.index)
        sigma = (sigma / 100.0) if sigma else 0.25
        r = 0.1
        best_strike = strikes[0]
        best_diff = float("inf")
        for k in strikes:
            delta = _option_delta(spot, k, T, r, sigma, cepe)
            diff = abs(delta - target)
            if diff < best_diff:
                best_diff = diff
                best_strike = k
        return best_strike

    async def _resolve_expiry(self) -> str:
        return await self._instr.nearest_weekly_expiry(self.bc.index)

    def _build_symbol(self, expiry: str, strike: float, cepe: str) -> str:
        return self._instr.option_symbol(self.bc.index, expiry, strike, cepe)

    def _premium_size(
        self, entry_premium: float, sl_premium: float, lot_size: int | None,
    ) -> tuple[int, int, float]:
        # Lots come from the risk budget and the outlay cap, never from the contract
        # size directly -- this method was already correct in that respect and is the
        # shape every other sizing path should follow. It only needs the authoritative
        # lot size, so an unresolved contract has no correct answer here.
        if not lot_size or lot_size <= 0:
            return 0, 0, 0.0
        risk_per_lot = (entry_premium - sl_premium) * lot_size
        if risk_per_lot <= 0:
            return 0, 0, 0.0
        risk_amt = self.bc.capital * self.bc.risk_per_trade_pct / 100.0
        lots = math.floor(risk_amt / risk_per_lot)
        max_outlay = self.bc.capital * self.bc.max_outlay_pct / 100.0
        max_lots = (
            math.floor(max_outlay / (entry_premium * lot_size))
            if entry_premium * lot_size > 0
            else 0
        )
        lots = min(lots, max_lots)
        if lots < 1:
            return 0, 0, 0.0
        r_points = entry_premium - sl_premium
        return lots, lots * lot_size, r_points

    def _get_rr(self) -> float:
        """Reward-to-risk multiple for the target, kept inside [rr_min, rr_max].

        It was a random draw between rr_min and rr_max, so the same setup got a
        different target each time and no backtest could be repeated. It is now the
        configured rr_target, held to the 1:2 to 1:5 band the platform promises.
        """
        lo, hi = sorted((self.bc.rr_min, self.bc.rr_max))
        rr = min(max(self.bc.rr_target, lo), hi)
        self._last_rr = round(rr, 2)
        return self._last_rr

    async def _mirror_user_ids(self) -> list[str]:
        """Users this strategy is assigned to, who copy its trades in paper."""
        if self.bc.backtest_mode or not self.bc.strategy_id:
            return []
        try:
            from core.db import async_supabase, get_supabase

            sid = self.bc.strategy_id
            rows = await async_supabase(
                lambda: get_supabase().table("strategy_assignments")
                .select("user_id")
                .eq("strategy_key", sid)
                .eq("active", True)
                .eq("mirror_enabled", True)
                .execute()
            )
            data = getattr(rows, "data", None) or []
        except Exception as e:  # noqa: BLE001 - a lookup failure must not block the master trade
            logger.warning("Mirror lookup failed for %s: %s", self.bc.strategy_id, e)
            return []
        owner = str(self.bc.user_id or "")
        users: list[str] = []
        for r in data:
            uid = str(r.get("user_id") or "")
            if uid and uid != owner and uid not in users:
                users.append(uid)
        return users

    async def _place_order(self, symbol: str, side: str, qty: int, tag: str, premium: float | None = None) -> None:
        if self.bc.backtest_mode:
            self._record_backtest_trade(symbol, side, qty, tag, premium)
            return
        is_buy = side.upper() == "BUY"
        sid = self.bc.strategy_id
        if is_buy:
            mirrors = await self._mirror_user_ids()
        else:
            mirrors = self._mirror_book.pop(symbol, [])
        owner = self.bc.user_id
        if is_buy and not _claim(owner, symbol, sid):
            owner_ok = False
            logger.info("%s: %s already held by %s, entry skipped (tag=%s)",
                        sid, symbol, _OPEN_HOLDER.get((owner, symbol)), tag)
        elif is_buy or symbol in self._owner_open:
            owner_ok = await self._submit_paper_order(owner, symbol, side, qty, tag)
        else:
            owner_ok = False
            logger.warning("%s: no filled entry for %s, exit not sent (tag=%s)", sid, symbol, tag)
        if owner_ok:
            if is_buy:
                self._owner_open.append(symbol)
                _OPEN_HOLDER[(owner, symbol)] = sid
            elif symbol in self._owner_open:
                self._owner_open.remove(symbol)
                if _OPEN_HOLDER.get((owner, symbol)) == sid:
                    _OPEN_HOLDER.pop((owner, symbol), None)
        filled_mirrors: list[str] = []
        for uid in mirrors:
            if is_buy and not _claim(uid, symbol, sid):
                continue
            if await self._submit_paper_order(uid, symbol, side, qty, tag):
                filled_mirrors.append(uid)
                if is_buy:
                    _OPEN_HOLDER[(uid, symbol)] = sid
                elif _OPEN_HOLDER.get((uid, symbol)) == sid:
                    _OPEN_HOLDER.pop((uid, symbol), None)
        if is_buy and filled_mirrors:
            self._mirror_book.setdefault(symbol, []).extend(filled_mirrors)
        if owner_ok and not self.bc.backtest_mode:
            copies = f"\ncopied for {len(filled_mirrors)} user(s)" if filled_mirrors else ""
            await send_telegram_alert(
                f"🟢 <b>Paper Trade</b>\n{self.bc.strategy_id}\n{symbol} {side} {qty}\ntag: {tag}{copies}"
            )

    async def _submit_paper_order(self, user_id: str, symbol: str, side: str, qty: int, tag: str) -> bool:
        """Places one strategy order for ``user_id``, always as a paper trade.

        Strategy orders never reach a broker: the platform is paper-only until broker
        empanelment, and without is_paper the gate would route a user with an active
        broker connection to that broker.
        """
        if not user_id:
            return False
        order = NormalizedOrder(
            symbol=symbol,
            exchange=Exchange.BSE if symbol.startswith("BSE:") else Exchange.NFO,
            side=OrderSide.BUY if side.upper() == "BUY" else OrderSide.SELL,
            order_type=OrderType.MARKET,
            product=ProductType.INTRADAY,
            quantity=qty,
            # ``orders.strategy_id`` is a UUID column for builder strategies; a runner
            # config id such as "B3-straddle-sensex" made every insert fail. The config
            # id travels in ``reason`` (the tag starts with it) instead.
            strategy_id=None,
            reason=tag,
            user_id=user_id,
            instrument_type=InstrumentType.OPT,
            is_paper=True,
        )
        order.client_order_id = generate_client_order_id(
            user_id, symbol, side,
            source="strategy", strategy_id=self.bc.strategy_id,
        )
        try:
            result = await gate_execute_order(user_id, order, source="strategy")
            if result.success:
                logger.info(
                    "Paper order placed: user=%s %s %d %s tag=%s status=%s",
                    user_id, symbol, qty, side, tag, result.status,
                )
                return True
            logger.warning(
                "Paper order failed: user=%s %s tag=%s msg=%s", user_id, symbol, tag, result.message,
            )
        except Exception as e:  # noqa: BLE001 - one user's failure must not stop the others
            logger.error("Paper order exception user=%s %s tag=%s: %s", user_id, symbol, tag, e)
        return False

    async def _flatten(self, reason: str) -> None:
        if not self.pos:
            return
        p = self.pos
        logger.info(
            "Flatten %s reason=%s held=%.1fmin R=%.2f",
            p["symbol"], reason, p.get("held_min", 0), p.get("r", 0),
        )
        await self._place_order(
            p["symbol"], "SELL", p["qty"],
            f"{self.bc.strategy_id}:exit:{reason}",
            premium=getattr(self, "_current_premium", None),
        )
        if not self.bc.backtest_mode:
            pnl = p.get("entry", 0) - getattr(self, "_current_premium", 0)
            await send_telegram_alert(
                f"🔴 <b>Trade Exit</b>\n{self.bc.strategy_id}\n{p['symbol']} SELL {p['qty']}\nreason: {reason}\npnl: {pnl:.2f}"
            )
        self.pos = None
        if reason in ("square_off", "kill_switch"):
            self.phase = Phase.DONE
        else:
            self.phase = (
                Phase.ARMED
                if self.trades_today < self.bc.max_trades_per_day
                else Phase.DONE
            )

    def _check_theta_time_stop(self, bar: Candle) -> bool:
        if not self.pos or self.pos.get("entry_ts") is None:
            return False
        held = (bar.timestamp - self.pos["entry_ts"]).total_seconds() / 60.0
        self.pos["held_min"] = held
        progress_R = 0.0
        if self.pos.get("r", 0) > 0:
            progress_R = (self._current_premium - self.pos["entry"]) / self.pos["r"]
        if held >= self.bc.time_stop_min and progress_R < self.bc.time_stop_min_R:
            logger.info("Theta time-stop: held=%.1fmin progress=%.2fR", held, progress_R)
            return True
        return False

    def _check_structure_invalidation(self, bar: Candle) -> bool:
        if not self.pos or self.pos.get("be_armed", False):
            return False
        cepe = self.pos.get("cepe", "")
        if cepe == "CE" and bar.close < self.or_high:
            return True
        if cepe == "PE" and bar.close > self.or_low:
            return True
        return False

    def _update_trail(self, premium: float) -> None:
        if not self.pos:
            return
        p = self.pos
        p["peak"] = max(p["peak"], premium)
        if not p.get("be_armed", False) and premium >= p["entry"] + p["r"]:
            p["sl"] = p["entry"]
            p["be_armed"] = True
            logger.info("Breakeven armed at %.2f", premium)
        if p.get("be_armed", False):
            trail = p["peak"] * (1 - self.bc.trail_giveback_pct / 100.0)
            p["sl"] = max(p["sl"], trail)

    # ---------- backtesting ----------

    def _bt_ts(self) -> str:
        ts = getattr(self, "_bt_candle_ts", None)
        return ts.isoformat() if ts is not None else datetime.now(IST).isoformat()

    def _record_backtest_trade(self, symbol: str, side: str, qty: int, tag: str, premium: float | None = None) -> None:
        direction = side.upper()
        if premium is None:
            premium = getattr(self, "_current_premium", 0.0)
        cost = premium * qty
        pnl = None
        entry_premium = None

        if direction == "BUY":
            self._backtest_capital -= cost
        else:
            pnl = 0.0
            for t in reversed(self._backtest_trades):
                if t.get("symbol") == symbol and t.get("side") == "BUY" and t.get("pnl") is None:
                    entry_premium = t["premium"]
                    pnl = (premium - entry_premium) * qty
                    t["pnl"] = round(pnl, 2)
                    t["exit_tag"] = tag
                    t["exit_ts"] = self._bt_ts()
                    break
            self._backtest_capital += premium * qty

        trade = {
            "symbol": symbol,
            "side": direction,
            "qty": qty,
            "premium": premium,
            "cost": cost,
            "tag": tag,
            "ts": self._bt_ts(),
            "phase": self.phase.value,
        }
        if pnl is not None:
            trade["pnl"] = round(pnl, 2)
        if entry_premium is not None:
            trade["entry_premium"] = entry_premium
        self._backtest_trades.append(trade)

        capital_info = f"pnl={pnl:.2f}" if pnl is not None else ""
        logger.info("[BT] %s %s %d @%.2f tag=%s capital=%.2f %s", direction, symbol, qty, premium, tag, self._backtest_capital, capital_info)

    def _record_backtest_equity(self, timestamp: str) -> None:
        self._backtest_equity.append({
            "ts": timestamp,
            "capital": round(self._backtest_capital, 2),
            "in_trade": self.pos is not None,
        })

    def get_backtest_results(self) -> dict:
        total_pnl = self._backtest_capital - self.bc.backtest_initial_capital
        # A trade is one entry and its exit. Both legs carry the P&L, so count
        # only the entry (BUY) legs, or every trade is counted twice.
        entries = [t for t in self._backtest_trades if t.get("side") == "BUY"]
        wins = [t for t in entries if (t.get("pnl") or 0) > 0]
        losses = [t for t in entries if (t.get("pnl") or 0) < 0]
        total_trades = len(entries)
        return {
            "initial_capital": self.bc.backtest_initial_capital,
            "final_capital": round(self._backtest_capital, 2),
            "total_pnl": round(total_pnl, 2),
            "return_pct": round(total_pnl / self.bc.backtest_initial_capital * 100, 2) if self.bc.backtest_initial_capital else 0,
            "total_trades": total_trades,
            "winning_trades": len(wins),
            "losing_trades": len(losses),
            "win_rate": round(len(wins) / total_trades * 100, 2) if total_trades else 0,
            "trades": self._backtest_trades,
            "equity": self._backtest_equity,
        }

    # ---------- persistence ----------

    async def _persist(self) -> None:
        if self.bc.backtest_mode:
            return  # backtest state lives in memory; a cache write per candle only slows it
        if not self._today_str or not self.bc.strategy_id:
            return
        state = self.to_state()
        await cache.set(
            f"buyer:{self.bc.strategy_id}:{self._today_str}",
            state, ttl=86400,
        )

    def to_state(self) -> dict:
        pos = dict(self.pos) if self.pos else None
        if pos and pos.get("entry_ts"):
            pos["entry_ts"] = pos["entry_ts"].isoformat()
        return {
            "phase": self.phase.value,
            "or_high": self.or_high,
            "or_low": self.or_low,
            "vols": self.vols,
            "trades_today": self.trades_today,
            "traded_dirs": list(self.traded_dirs),
            "lot_size": self.lot_size,
            "step": self.step,
            "pos": pos,
            "mirror_book": self._mirror_book,
            "owner_open": self._owner_open,
        }

    def from_state(self, s: dict) -> None:
        self.phase = Phase(s.get("phase", Phase.BUILDING_OR.value))
        self.or_high = s.get("or_high", 0.0)
        self.or_low = s.get("or_low", float("inf"))
        self.vols = s.get("vols", [])
        self.trades_today = s.get("trades_today", 0)
        self.traded_dirs = set(s.get("traded_dirs", []))
        # A cached lot size is re-resolved rather than trusted. Contract lot sizes are
        # revised on expiry cycles, so yesterday's value can be wrong today, and a
        # restored one would silently size today's position against it. An absent or
        # invalid cached value leaves it unresolved, which is the honest state.
        cached_lot = s.get("lot_size")
        cached_lot = int(cached_lot) if isinstance(cached_lot, (int, float)) and cached_lot > 0 else None
        # Prefer a fresh resolution over the cached value. Contract lot sizes are revised
        # on expiry cycles, so yesterday's number can be wrong today and a restored one
        # would silently size today's position against it. The cache is only a fallback
        # for when the master cannot be reached.
        self.lot_size = self._instr.lot_size(self.bc.index) or cached_lot
        self.step = s.get("step", 0)
        self.pos = s.get("pos")
        book = s.get("mirror_book") or {}
        self._mirror_book = {str(k): [str(u) for u in v] for k, v in book.items() if isinstance(v, list)}
        self._owner_open = [str(x) for x in (s.get("owner_open") or [])]
        if self.pos and self.pos.get("entry_ts"):
            self.pos["entry_ts"] = datetime.fromisoformat(self.pos["entry_ts"])
