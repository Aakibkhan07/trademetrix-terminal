"""Signal Option Buyer: any candle-signal strategy, traded as an option buyer.

A signal strategy (MACD cross, RSI reversion, ORB and the rest) reads the index
candles and says BUY or SELL. This wrapper turns BUY into an at-the-money CE
purchase and SELL into a PE purchase, and manages the option the same way as
every other buyer strategy: a premium stop, a 1:2 to 1:5 target, breakeven at
+1R then a trailing stop, a theta time-stop and the 15:20 square-off.

Config: ``signal_key`` (a registered signal strategy), ``signal_params`` (its
own settings), plus the usual BuyerConfig settings.
"""
from __future__ import annotations

import logging
from datetime import time
from typing import Optional

from core.models import Candle, OrderSide
from strategies.base import BaseStrategy, SignalResult
from strategies.buyer_base import Phase, candle_ist_time
from strategies.momentum_buyer import MomentumBreakoutBuyer

logger = logging.getLogger(__name__)

#: No new entries in the first 15 minutes, while the open settles.
ENTRY_START = time(9, 30)


class SignalOptionBuyer(MomentumBreakoutBuyer):
    name = "signal_option_buyer"
    description = "Option buyer driven by a candle-signal strategy"

    def __init__(self, config: dict | None = None):
        super().__init__(config)
        cfg = config or {}
        self.signal_key: str = str(cfg.get("signal_key") or "")
        params = dict(cfg.get("signal_params") or {})
        params.setdefault("symbol", self.bc.index)
        # Signal strategies size in lots; the wrapper sizes the option itself, so
        # the inner strategy only needs a non-zero quantity to emit its signal.
        params.setdefault("lot_size", 1)
        from strategies import get_strategy

        self._signal: BaseStrategy = get_strategy(self.signal_key)(params)

    async def on_start(self) -> None:
        await super().on_start()
        await self._signal.on_start()
        if self.phase == Phase.BUILDING_OR:
            self.phase = Phase.ARMED

    async def on_stop(self) -> None:
        await self._signal.on_stop()
        await super().on_stop()

    async def warm_up(self, candles: list[Candle]) -> int:
        # The inner signal strategy keeps its own indicator history; feeding it the
        # past candles only updates that history. Its signals are ignored here, so
        # nothing is traded on a candle that has already closed.
        taken = 0
        for c in candles:
            try:
                await self._signal.on_candle(c)
                taken += 1
            except Exception as e:  # noqa: BLE001 - a bad candle skips one step of warm-up
                logger.debug("%s: warm-up candle skipped: %s", self.bc.strategy_id, e)
        return taken

    async def _on_15m(self, candle: Candle) -> Optional[SignalResult]:
        # A new day resets the phase to BUILDING_OR; this strategy has no opening
        # range, so it is ready to trade at once.
        if self.phase == Phase.BUILDING_OR:
            self.phase = Phase.ARMED
        t = candle_ist_time(candle)
        try:
            res = await self._signal.on_candle(candle)
        except Exception as e:  # noqa: BLE001 - a signal error skips one candle
            logger.warning("%s: signal %s failed: %s", self.bc.strategy_id, self.signal_key, e)
            res = None
        if await self._is_kill_switched():
            return await self._handle_signal("kill_switch")
        if t >= self.bc.square_off:
            return await self._handle_signal("square_off")
        if self.phase == Phase.IN_TRADE:
            await self._manage(candle)
        elif (
            self.phase == Phase.ARMED
            and ENTRY_START <= t < self.bc.last_entry
            and self.trades_today < self.bc.max_trades_per_day
            and res is not None and res.orders
        ):
            side = res.orders[0].side
            cepe = "CE" if side == OrderSide.BUY else "PE"
            if cepe not in self.traded_dirs:
                await self._enter(cepe, candle.close)
        await self._persist()
        return None

    def _check_structure_invalidation(self, bar: Candle) -> bool:
        # There is no opening range to invalidate; exits come from the premium.
        return False
