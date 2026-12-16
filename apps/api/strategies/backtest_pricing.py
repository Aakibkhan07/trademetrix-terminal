"""Option prices for buyer-strategy backtests, estimated from the index and India VIX.

The buyer strategies ask ``instrument_service`` for an expiry, strikes and an option's
last price. In a backtest those calls went to the live option chain, so every past
trade was bought and sold at *today's* price for *today's* expiry and P&L was about
zero. Fyers keeps no history for expired weekly contracts, so the backtest prices
each option with Black-Scholes instead:

* spot: the close of the index candle being replayed;
* expiry: the weekly expiry in force on that candle's date (same day on expiry day
  until 15:30 IST);
* volatility: the previous session's India VIX close (no look-ahead), else a fixed
  default that the result reports;
* time: from the candle's IST time to 15:30 IST on the expiry date.

These are estimates, not traded prices. Results carry ``pricing: "estimated"``.
"""
from __future__ import annotations

import bisect
import math
from datetime import date, datetime, time, timedelta, timezone
from typing import Optional

IST = timezone(timedelta(hours=5, minutes=30))
MARKET_CLOSE = time(15, 30)
RISK_FREE = 0.065
DEFAULT_IV_PCT = 13.0
TICK = 0.05
#: Weekly expiry weekday (Mon=0). NSE moved Nifty weeklies to Tuesday in Sep 2025;
#: BSE Sensex weeklies are Thursday.
WEEKLY_EXPIRY_WEEKDAY = {"NIFTY": 1, "SENSEX": 3, "BANKEX": 0}


def _norm_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def black_scholes(spot: float, strike: float, years: float, rate: float, sigma: float, cepe: str) -> float:
    if spot <= 0 or strike <= 0:
        return 0.0
    if years <= 0 or sigma <= 0:
        return max(spot - strike, 0.0) if cepe == "CE" else max(strike - spot, 0.0)
    sq = sigma * math.sqrt(years)
    d1 = (math.log(spot / strike) + (rate + 0.5 * sigma * sigma) * years) / sq
    d2 = d1 - sq
    disc = math.exp(-rate * years)
    if cepe == "CE":
        return spot * _norm_cdf(d1) - strike * disc * _norm_cdf(d2)
    return strike * disc * _norm_cdf(-d2) - spot * _norm_cdf(-d1)


def weekly_expiry_for(index: str, when: datetime) -> date:
    """The weekly expiry trading on ``when`` (IST): today if it is expiry day before
    the close, otherwise the next expiry weekday."""
    wd = WEEKLY_EXPIRY_WEEKDAY.get(index.upper(), 3)
    d = when.date()
    ahead = (wd - d.weekday()) % 7
    if ahead == 0 and when.time() >= MARKET_CLOSE:
        ahead = 7
    return d + timedelta(days=ahead)


class BacktestInstruments:
    """Drop-in for ``instrument_service`` while a buyer strategy replays history."""

    def __init__(self, live, vix_closes: Optional[dict[date, float]] = None):
        self._live = live
        self._vix_dates = sorted((vix_closes or {}).keys())
        self._vix = dict(vix_closes or {})
        self.now: datetime | None = None
        self.spot: float = 0.0
        self.iv_source = "india_vix" if self._vix else f"default_{DEFAULT_IV_PCT:g}"

    # -- clock -------------------------------------------------------------
    def set_clock(self, when_ist: datetime, spot: float) -> None:
        if when_ist.tzinfo is None:
            when_ist = when_ist.replace(tzinfo=IST)
        self.now = when_ist.astimezone(IST)
        if spot > 0:
            self.spot = float(spot)

    def _sigma(self) -> float:
        if self._vix_dates and self.now is not None:
            i = bisect.bisect_left(self._vix_dates, self.now.date())  # previous session only
            if i > 0:
                return self._vix[self._vix_dates[i - 1]] / 100.0
        return DEFAULT_IV_PCT / 100.0

    # -- instrument_service interface ----------------------------------------
    def lot_size(self, index: str) -> int | None:
        return self._live.lot_size(index)

    def strike_step(self, index: str) -> int:
        return self._live.strike_step(index)

    def option_symbol(self, index: str, expiry: str, strike: float, option_type: str) -> str:
        return self._live.option_symbol(index, expiry, strike, option_type)

    def iv_percentile(self, index: str) -> Optional[float]:
        return None

    async def nearest_weekly_expiry(self, index: str) -> str:
        when = self.now or datetime.now(IST)
        return weekly_expiry_for(index, when).strftime("%d%b%Y").upper()

    async def days_to_expiry(self, index: str, expiry: str) -> int:
        try:
            exp = datetime.strptime(expiry, "%d%b%Y").date()
        except ValueError:
            return 7
        today = (self.now or datetime.now(IST)).date()
        return max((exp - today).days, 1)

    async def strikes(self, index: str) -> list[float]:
        step = self.strike_step(index) or 50
        if self.spot <= 0:
            return []
        atm = round(self.spot / step) * step
        return [float(atm + k * step) for k in range(-20, 21)]

    def _years_to_expiry(self, expiry: str) -> float:
        try:
            exp = datetime.strptime(expiry, "%d%b%Y").date()
        except ValueError:
            return 7 / 365.0
        close = datetime.combine(exp, MARKET_CLOSE, tzinfo=IST)
        now = self.now or datetime.now(IST)
        minutes = max((close - now).total_seconds() / 60.0, 1.0)
        return minutes / (365.0 * 24 * 60)

    async def option_ltp(self, index: str, expiry: str, strike: float, option_type: str) -> float:
        price = black_scholes(self.spot, float(strike), self._years_to_expiry(expiry), RISK_FREE,
                              self._sigma(), option_type.upper())
        return max(round(round(price / TICK) * TICK, 2), TICK)

    async def option_iv(self, index: str, expiry: str, strike: float, option_type: str) -> float:
        return self._sigma() * 100.0
