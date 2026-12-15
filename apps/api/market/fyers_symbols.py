"""Fyers symbology for NSE/BSE cash, index futures and index/stock options.

One place builds and reads Fyers symbols, because the app had four builders and none
agreed. The formats (Fyers symbol master, and this repo's own test fixtures such as
``SENSEX2680679000CE``):

    cash        NSE:RELIANCE-EQ
    index       NSE:NIFTY50-INDEX, BSE:SENSEX-INDEX
    future      NSE:NIFTY26DECFUT                      {YY}{MMM}FUT
    weekly opt  NSE:NIFTY26D1624000CE                  {YY}{M}{DD}{strike}{CE|PE}
    monthly opt NSE:NIFTY26DEC24000CE                  {YY}{MMM}{strike}{CE|PE}

``M`` in the weekly form is one character: 1-9 for Jan-Sep, then O, N, D.

What went wrong before: the old builder wrote ``NSE:NIFTY16DEC24000CE`` (day + month,
no year) for every expiry. That is neither form above, so Fyers priced nothing, paper
option orders never filled and live ones would have been rejected. The gate's parser
also read the UI's compact ``NIFTY16DEC24000CE`` as "16 DEC 2024, strike 000".
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta

MONTHS = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")
_MONTH_NUM = {m: i + 1 for i, m in enumerate(MONTHS)}
WEEKLY_MONTH_CODE = {1: "1", 2: "2", 3: "3", 4: "4", 5: "5", 6: "6", 7: "7", 8: "8", 9: "9",
                     10: "O", 11: "N", 12: "D"}
_WEEKLY_CODE_MONTH = {v: k for k, v in WEEKLY_MONTH_CODE.items()}

#: Underlyings whose derivatives trade on BSE.
BSE_UNDERLYINGS = frozenset({"SENSEX", "BANKEX", "SENSEX50"})

#: Index spot symbols, keyed by the underlying name traders use.
INDEX_SPOT = {
    "NIFTY": "NSE:NIFTY50-INDEX",
    "BANKNIFTY": "NSE:NIFTYBANK-INDEX",
    "FINNIFTY": "NSE:FINNIFTY-INDEX",
    "MIDCPNIFTY": "NSE:MIDCPNIFTY-INDEX",
    "SENSEX": "BSE:SENSEX-INDEX",
    "BANKEX": "BSE:BANKEX-INDEX",
}

#: Series suffixes that are already complete cash symbols.
_CASH_SERIES = ("-EQ", "-BE", "-BZ", "-SM", "-ST", "-INDEX", "-GB", "-IV", "-RR")

_WEEKLY_RE = re.compile(r"^([A-Z&-]+?)(\d{2})([1-9OND])(\d{2})(\d+(?:\.\d+)?)(CE|PE)$")
_MONTHLY_RE = re.compile(r"^([A-Z&-]+?)(\d{2})(JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|OCT|NOV|DEC)(\d+(?:\.\d+)?)(CE|PE)$")
_FUT_RE = re.compile(r"^([A-Z&-]+?)(\d{2})(JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|OCT|NOV|DEC)FUT$")
_UNDERLYING_RE = re.compile(r"^(?:[A-Z]+:)?([A-Z&-]+?)(?=\d|$)")


def exchange_for(underlying: str) -> str:
    return "BSE" if underlying.upper() in BSE_UNDERLYINGS else "NSE"


def underlying_of(symbol: str) -> str:
    """Leading name of a derivative or compact symbol: ``NIFTY16DEC24000CE`` -> ``NIFTY``."""
    m = _UNDERLYING_RE.match((symbol or "").upper().strip())
    return m.group(1) if m else ""


def is_monthly_expiry(expiry: date) -> bool:
    """The last expiry of its month is the monthly contract.

    Exchanges move an expiry to the previous trading day for a holiday, so the rule is
    "no further weekly expiry falls in the same month", not "is the last Tuesday".
    """
    return (expiry + timedelta(days=7)).month != expiry.month


def _strike_text(strike: float) -> str:
    value = float(strike)
    return str(int(value)) if value == int(value) else f"{value:g}"


def option_symbol(underlying: str, expiry: date, strike: float, option_type: str,
                  *, monthly: bool | None = None) -> str:
    und = underlying.upper().split(":")[-1]
    opt = option_type.upper()
    if opt not in ("CE", "PE"):
        raise ValueError(f"option type must be CE or PE, got {option_type!r}")
    yy = f"{expiry.year % 100:02d}"
    if monthly is None:
        monthly = is_monthly_expiry(expiry)
    if monthly:
        body = f"{und}{yy}{MONTHS[expiry.month - 1]}{_strike_text(strike)}{opt}"
    else:
        body = f"{und}{yy}{WEEKLY_MONTH_CODE[expiry.month]}{expiry.day:02d}{_strike_text(strike)}{opt}"
    return f"{exchange_for(und)}:{body}"


def future_symbol(underlying: str, expiry: date) -> str:
    und = underlying.upper().split(":")[-1]
    return f"{exchange_for(und)}:{und}{expiry.year % 100:02d}{MONTHS[expiry.month - 1]}FUT"


def cash_symbol(symbol: str, exchange: str = "NSE") -> str:
    s = (symbol or "").upper().strip()
    if s in INDEX_SPOT:
        return INDEX_SPOT[s]
    if ":" in s:
        exch, rest = s.split(":", 1)
    else:
        exch, rest = (exchange or "NSE").upper(), s
    if exch not in ("NSE", "BSE"):
        exch = "NSE"
    if not rest.endswith(_CASH_SERIES):
        rest = f"{rest}-EQ"
    return f"{exch}:{rest}"


def parse_expiry(text: str | date | None, *, today: date | None = None) -> date | None:
    """Read an expiry the app passes around.

    Accepts ISO ``2026-12-16``, ``16-12-2026``, ``16DEC2026``, ``16DEC26`` and the option
    chain's display code ``16DEC`` (no year: the nearest such date that has not passed
    by more than a day).
    """
    if text is None:
        return None
    if isinstance(text, datetime):
        return text.date()
    if isinstance(text, date):
        return text
    raw = str(text).strip().upper().replace(" ", "")
    if not raw:
        return None
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d%b%Y", "%d%b%y", "%d-%b-%Y", "%Y%m%d"):
        try:
            return datetime.strptime(raw[:10] if fmt == "%Y-%m-%d" else raw, fmt).date()
        except ValueError:
            continue
    m = re.fullmatch(r"(\d{1,2})([A-Z]{3})", raw)
    if m and m.group(2) in _MONTH_NUM:
        today = today or date.today()
        day, month = int(m.group(1)), _MONTH_NUM[m.group(2)]
        for year in (today.year, today.year + 1):
            try:
                candidate = date(year, month, day)
            except ValueError:
                continue
            if candidate >= today - timedelta(days=1):
                return candidate
    return None


def _last_weekday_of_month(year: int, month: int, weekday: int) -> date:
    nxt = date(year + (month == 12), (month % 12) + 1, 1)
    d = nxt - timedelta(days=1)
    while d.weekday() != weekday:
        d -= timedelta(days=1)
    return d


def monthly_expiry_estimate(underlying: str, year: int, month: int) -> date:
    """Last Tuesday (NSE) or Thursday (BSE) of the month. A holiday can move the real
    date a day earlier; use it to order contracts, never to label a fill."""
    weekday = 3 if exchange_for(underlying) == "BSE" else 1
    return _last_weekday_of_month(year, month, weekday)


def _plausible(expiry: date) -> bool:
    """Listed contracts expire within a few years either side of today."""
    return abs(expiry.year - date.today().year) <= 3


def parse_option_symbol(symbol: str) -> dict | None:
    """Read a Fyers option symbol into its parts, or None.

    Only the two Fyers forms are accepted. The UI's compact ``NIFTY16DEC24000CE`` is
    deliberately not parsed here: ``NIFTY26DEC24000CE`` is a valid monthly Fyers symbol,
    so the compact form is ambiguous. Orders carry strike/expiry/type fields instead,
    and :func:`normalize_order_symbol` builds from those.
    """
    s = (symbol or "").upper().strip()
    if ":" not in s:
        # Fyers symbols always carry the exchange. Without it, "NIFTY16DEC24000CE"
        # (16 Dec, strike 24000) also reads as a 2016 monthly contract.
        return None
    exch, s = s.split(":", 1)
    m = _WEEKLY_RE.match(s)
    if m:
        und, yy, mcode, dd, strike, opt = m.groups()
        try:
            expiry = date(2000 + int(yy), _WEEKLY_CODE_MONTH[mcode], int(dd))
        except ValueError:
            expiry = None
        if expiry is not None and _plausible(expiry):
            return {"underlying": und, "exchange": exch or exchange_for(und), "expiry": expiry,
                    "monthly": False, "strike": float(strike), "option_type": opt}
    m = _MONTHLY_RE.match(s)
    if m:
        und, yy, mon, strike, opt = m.groups()
        expiry = monthly_expiry_estimate(und, 2000 + int(yy), _MONTH_NUM[mon])
        if not _plausible(expiry):
            # e.g. the old builder's "NSE:NIFTY16DEC24000CE" read as December 2016.
            return None
        return {"underlying": und, "exchange": exch or exchange_for(und), "expiry": expiry,
                "monthly": True, "strike": float(strike), "option_type": opt}
    return None


def is_fyers_derivative(symbol: str) -> bool:
    s = (symbol or "").upper()
    rest = s.split(":", 1)[-1]
    return bool(":" in s and (parse_option_symbol(s) or _FUT_RE.match(rest)))


def normalize_order_symbol(symbol: str, *, instrument_type: str = "", strike: float | None = None,
                           expiry: str | date | None = None, option_type: str | None = None,
                           exchange: str = "NSE", today: date | None = None) -> str:
    """The Fyers symbol for an order, built from its fields when they are given.

    Returns the input unchanged when it cannot tell, so a caller never loses an order
    to normalisation; the quote simply stays unavailable, as before.
    """
    s = (symbol or "").upper().strip()
    itype = (instrument_type or "").upper()
    opt = (option_type or "").upper()
    if opt in ("CE", "PE") and strike:
        if is_fyers_derivative(s):
            return s
        exp = parse_expiry(expiry, today=today)
        und = underlying_of(s)
        if exp and und:
            return option_symbol(und, exp, float(strike), opt)
        return s
    if itype in ("FUT", "FUTIDX", "FUTSTK"):
        if is_fyers_derivative(s):
            return s
        und = underlying_of(s)
        exp = parse_expiry(expiry, today=today)
        if und and exp:
            return future_symbol(und, exp)
        if und:
            today = today or date.today()
            exp = monthly_expiry_estimate(und, today.year, today.month)
            if exp < today:
                nxt = date(today.year + (today.month == 12), today.month % 12 + 1, 1)
                exp = monthly_expiry_estimate(und, nxt.year, nxt.month)
            return future_symbol(und, exp)
        return s
    if itype in ("", "EQ", "EQUITY", "CASH", "INDEX"):
        rest = s.split(":", 1)[-1]
        if re.search(r"\d", rest) and (rest.endswith(("CE", "PE", "FUT"))):
            return s  # a derivative we could not read; leave it alone
        exch = "BSE" if (exchange or "").upper() == "BSE" else "NSE"
        return cash_symbol(s, exch)
    return s
