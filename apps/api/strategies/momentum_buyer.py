"""B1 — Intraday Momentum Breakout Buyer.

Buys ATM/ITM options on opening-range breakout with volume confirmation.
Manages position on option premium: initial SL, R-target, breakeven at +1R,
peak-trailing giveback, theta time-stop, and structure invalidation.
"""
import logging
from typing import Optional

from core.models import Candle
from market.instrument_service import instrument_service
from strategies.base import SignalResult
from strategies.buyer_base import IST, BuyerBase, Phase, candle_ist_time

logger = logging.getLogger(__name__)


def candle_ist_date(candle: Candle):
    ts = candle.timestamp
    return (ts.astimezone(IST) if ts.tzinfo else ts).date()


def opening_range_from_history(rows: list[dict], day, or_start, or_end) -> tuple[float, float]:
    """High and low of the candles that start in [or_start, or_end) IST on ``day``."""
    from datetime import datetime

    high, low = 0.0, float("inf")
    for r in rows or []:
        try:
            ts = datetime.fromisoformat(str(r["timestamp"]).replace("Z", "+00:00"))
        except (KeyError, ValueError):
            continue
        ts = ts.astimezone(IST) if ts.tzinfo else ts
        if ts.date() != day or not (or_start <= ts.time() < or_end):
            continue
        high = max(high, float(r.get("high") or 0))
        low = min(low, float(r.get("low") or float("inf")))
    return high, low


class MomentumBreakoutBuyer(BuyerBase):
    name = "momentum_breakout_buyer"
    description = "Intraday momentum option buyer — OR breakout + volume + premium management"

    async def _on_15m(self, candle: Candle) -> Optional[SignalResult]:
        t = candle_ist_time(candle)
        if await self._is_kill_switched():
            return await self._handle_signal("kill_switch")
        if t >= self.bc.square_off:
            return await self._handle_signal("square_off")
        if self.phase == Phase.BUILDING_OR:
            if t >= self.bc.or_end and (self.or_high <= 0 or self.or_low == float("inf")):
                await self._recover_or(candle)
            self._build_or(candle, t)
        elif self.phase == Phase.ARMED and t < self.bc.last_entry:
            await self._check_entry(candle)
        elif self.phase == Phase.IN_TRADE:
            await self._manage(candle)
        self.vols.append(candle.volume)
        self.vols = self.vols[-self.bc.vol_lookback:]
        await self._persist()
        return None

    async def on_candle(self, candle: Candle) -> Optional[SignalResult]:
        return await super().on_candle(candle)

    async def _handle_signal(self, reason: str) -> Optional[SignalResult]:
        await self._flatten(reason)
        await self._persist()
        return None

    # ---------- OR build ----------

    async def _recover_or(self, candle: Candle) -> None:
        """Rebuild today's opening range from the index's 5-minute history.

        A restart while the 09:15 candle is still forming loses that candle, and with it
        the opening range, so the strategy would sit out the whole day. The range is a
        fact of the market, not of this process, so it is read back from history.
        Live only: a backtest feeds every candle from the start of the day.
        """
        if self.bc.backtest_mode:
            return
        from datetime import datetime

        day = candle_ist_date(candle)
        if day != datetime.now(IST).date():
            return  # only today's live session can be read back this way
        try:
            from market.historical import historical_engine

            rows = await historical_engine.get_historical(
                self.bc.index, "BSE" if self.bc.index == "SENSEX" else "NSE",
                interval="5m", days=1, user_id=self.bc.user_id or None,
            )
        except Exception as e:  # noqa: BLE001 - without history the old behaviour stands
            logger.warning("%s: could not read history to rebuild the opening range: %s",
                           self.bc.strategy_id or self.name, e)
            return
        high, low = opening_range_from_history(
            rows, day, self.bc.or_start, self.bc.or_end,
        )
        if high > 0 and low != float("inf"):
            self.or_high, self.or_low = high, low
            logger.info("%s: opening range rebuilt from history: high=%.2f low=%.2f",
                        self.bc.strategy_id or self.name, high, low)

    def _build_or(self, bar: Candle, t) -> None:
        if t < self.bc.or_end:
            self.or_high = max(self.or_high, bar.high)
            self.or_low = min(self.or_low, bar.low)
        elif self.or_high <= 0 or self.or_low == float("inf"):
            # Started after the opening range closed (a mid-day start or a restart that
            # lost the day's state): there is no range to break out of. Arming with the
            # empty 0/inf range made the first candle a "breakout" and bought at once.
            self.phase = Phase.DONE
            logger.warning(
                "%s: no opening range for today (first candle %s IST is after %s); "
                "no entries until tomorrow",
                self.bc.strategy_id or self.name, t, self.bc.or_end,
            )
        else:
            self.phase = Phase.ARMED
            logger.info("OR locked: high=%.2f low=%.2f", self.or_high, self.or_low)

    # ---------- entry ----------

    async def _check_entry(self, bar: Candle) -> None:
        if self.trades_today >= self.bc.max_trades_per_day:
            return

        avg_vol = sum(self.vols) / len(self.vols) if self.vols else 0
        if avg_vol <= 0 and bar.volume <= 0 and len(self.vols) >= 2 and not self.bc.backtest_mode:
            # The live index feed carries no traded volume (an index has none), so
            # every candle here has volume 0 and the volume check could never pass:
            # the strategy would never enter. Without volume data the breakout
            # itself is the signal.
            if not getattr(self, "_no_volume_noted", False):
                self._no_volume_noted = True
                logger.info("%s: index feed has no volume; breakout entries skip the volume check",
                            self.bc.strategy_id or self.name)
        elif avg_vol <= 0 or bar.volume <= self.bc.vol_mult * avg_vol:
            return

        if bar.close > self.or_high and "CE" not in self.traded_dirs:
            await self._enter("CE", bar.close)
        elif bar.close < self.or_low and "PE" not in self.traded_dirs:
            await self._enter("PE", bar.close)

    async def _enter(self, cepe: str, spot: float) -> None:
        await self._send_radar_alert(f"{cepe} @ {spot}\nOR Breakout + Volume Confirmation")
        if await self._check_iv_gate():
            return

        expiry = await self._resolve_expiry()
        strike = await self._resolve_strike(spot, cepe)
        symbol = self._build_symbol(expiry, strike, cepe)

        p0 = await self._instr.option_ltp(self.bc.index, expiry, strike, cepe)
        if p0 <= 0:
            logger.warning("Entry skip: zero LTP for %s", symbol)
            return

        sl_prem = p0 * (1 - self.bc.sl_pct / 100.0)
        lots, qty, r_points = self._premium_size(p0, sl_prem, self.lot_size)
        if lots < 1:
            logger.warning("Entry skip: sizing<1 lot prem=%.2f sl=%.2f", p0, sl_prem)
            return

        logger.info("ENTER %s spot=%.2f strike=%.0f prem=%.2f lots=%d qty=%d R=%.2f",
                     cepe, spot, strike, p0, lots, qty, r_points)
        await self._place_order(symbol, "BUY", qty, f"{self.bc.strategy_id}:entry", premium=p0)

        rr = self._get_rr()
        self.pos = {
            "cepe": cepe, "symbol": symbol, "strike": strike, "expiry": expiry,
            "entry": p0, "sl": sl_prem, "target": p0 + rr * r_points,
            "r": r_points, "lots": lots, "qty": qty, "peak": p0,
            "be_armed": False, "entry_ts": None, "held_min": 0, "rr": rr,
        }
        self.trades_today += 1
        self.traded_dirs.add(cepe)
        self.phase = Phase.IN_TRADE

    # ---------- management ----------

    async def _manage(self, bar: Candle) -> None:
        if not self.pos:
            return

        if self.pos["entry_ts"] is None:
            self.pos["entry_ts"] = bar.timestamp

        # Fetch current premium
        prem = await self._instr.option_ltp(
            self.bc.index, self.pos["expiry"], self.pos["strike"], self.pos["cepe"],
        )
        if prem <= 0:
            return

        self._current_premium = prem
        self._update_trail(prem)

        # Exit checks
        if self._check_theta_time_stop(bar):
            return await self._flatten("theta_time_stop")
        if self._check_structure_invalidation(bar):
            return await self._flatten("structure_invalidation")
        if prem <= self.pos["sl"]:
            return await self._flatten("stop_loss" if not self.pos.get("be_armed") else "trail_stop")
        if prem >= self.pos["target"]:
            return await self._flatten("target")
