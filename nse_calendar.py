"""Offline NSE cash-equity and index candle clock. All times are IST.

The F&O screens use NSE cash underlyings, not derivative contract ticks.
This is the common chart window, not a per-security auction/order clock.
Source links, update procedure and coverage limits are in the review notes.
"""
from __future__ import annotations

from calendar import monthrange
from datetime import date, timedelta
from functools import lru_cache
import warnings

import pandas as pd

IST = "Asia/Kolkata"
FIRST = date(2026, 1, 1)
LAST = date(2027, 12, 31)
DAY = timedelta(days=1)
PUBLICATION_DELAY = pd.Timedelta(minutes=15)
CACHE_VERSION = "nse-cash-2026-12-25-v1"

# NSE/CMTR/71775 + FAOP/71777, amended by CMTR/72260 + FAOP/72262
# (15 Jan municipal election). NSE/CMTR/78111 + FAOP/78112 for 2027.
# Weekends are closed unless a special session explicitly overrides them.
HOLIDAYS = frozenset(map(date.fromisoformat, """
2026-01-15 2026-01-26 2026-03-03 2026-03-26 2026-03-31 2026-04-03
2026-04-14 2026-05-01 2026-05-28 2026-06-26 2026-09-14 2026-10-02
2026-10-20 2026-11-10 2026-11-24 2026-12-25
2027-01-26 2027-03-10 2027-03-22 2027-03-26 2027-04-14 2027-04-15
2027-04-19 2027-05-17 2027-06-16 2027-10-29
""".split()))
REGULAR = ("09:15", "15:30")
SPECIAL = {
    date(2026, 2, 1): REGULAR,              # CMTR/72349, Union Budget
    date(2026, 11, 8): ("14:20", "15:30"),  # CMTR/76941, cash chart window
}
# Announced date, hours not yet notified. Move to SPECIAL after verification.
PENDING = frozenset({date(2027, 10, 29)})


def as_ist(value=None):
    stamp = pd.Timestamp.now(tz=IST) if value is None else pd.Timestamp(value)
    return stamp.tz_localize(IST) if stamp.tzinfo is None else stamp.tz_convert(IST)


@lru_cache(maxsize=8192)
def session(day: date):
    """Known chart window [open, close), or None. Key by local date only."""
    if day > LAST or day in PENDING:
        return None
    hours = SPECIAL.get(day)
    if hours is None:
        if day.weekday() >= 5 or day in HOLIDAYS:
            return None
        # Before FIRST use the old weekday rule for historical period labels.
        hours = REGULAR
    return tuple(pd.Timestamp(f"{day} {t}", tz=IST) for t in hours)


@lru_cache(maxsize=1)
def _expired():
    warnings.warn(f"NSE calendar ends {LAST}. Live feed disabled. Using the last verified close.",
                  RuntimeWarning, stacklevel=2)


def is_market_open(now=None):
    now = as_ist(now)
    if pd.isna(now):
        return False
    if now.date() > LAST:
        _expired()
    window = session(now.date())
    return window is not None and window[0] <= now < window[1]


def previous_close(day: date):
    """Last confirmed session strictly before this local day."""
    day = min(day - DAY, LAST)
    while not (window := session(day)):
        day -= DAY
    return window[1]


def next_session(day: date):
    """Next confirmed session; do not skip an announced session with unknown hours."""
    day += DAY
    while day <= LAST:
        if day in PENDING:
            return None
        if window := session(day):
            return window
        day += DAY
    return None


@lru_cache(maxsize=8192)
def period_close(day: date, tf: str):
    """Period of a provider label, including non-trading Monday/month starts."""
    if tf == "1w":
        end = day + timedelta(days=6 - day.weekday())  # Monday through Sunday
        start = end - timedelta(days=6)
    elif tf == "1mo":
        start = day.replace(day=1)
        end = day.replace(day=monthrange(day.year, day.month)[1])
    else:
        raise ValueError(tf)
    if start > LAST:
        return pd.NaT
    # The last covered Friday (31 Dec 2027) ends a week spanning a weekend.
    while end >= start:
        if end in PENDING or (end > LAST and end.weekday() < 5):
            return pd.NaT  # never finalize on Thursday ahead of pending Muhurat
        window = session(end)
        if window:
            return window[1]
        end -= DAY
    return pd.NaT


def expected_end(tf, now, intraday):
    now = as_ist(now)
    if pd.isna(now):
        return None
    if now.date() > LAST:
        _expired()
        now = previous_close(LAST + DAY)
    day = now.date()
    if tf in ("1w", "1mo"):
        while True:
            close = period_close(day, tf)
            if pd.notna(close) and close <= now:
                return close
            day = (day - timedelta(days=day.weekday()) if tf == "1w"
                   else day.replace(day=1)) - DAY
    if tf not in intraday and tf != "1d":
        return None
    window = session(day)
    if window:
        start, close = window
        if now >= close:
            return close
        if tf in intraday and now >= start:
            width = pd.Timedelta(minutes=intraday[tf])
            count = (now - start) // width
            if count:
                return start + count * width
    return previous_close(day)


@lru_cache(maxsize=1)
def _table():
    """Build once, then vectorize lookups across large provider histories."""
    days = pd.date_range(FIRST, LAST + timedelta(days=6 - LAST.weekday()), tz=IST)
    windows = [session(d) or (pd.NaT, pd.NaT) for d in days.date]
    columns = {"open": [w[0] for w in windows], "1d": [w[1] for w in windows]}
    for tf in ("1w", "1mo"):
        columns[tf] = [period_close(d, tf) for d in days.date]
    return days, {key: pd.DatetimeIndex(values, tz=IST) for key, values in columns.items()}


def _lookup(idx, *keys):
    days, table = _table()
    local = idx.normalize()
    positions = days.get_indexer(local)
    old = local < days[0]
    for key in keys:
        values = table[key].take(positions, allow_fill=True, fill_value=pd.NaT)
        if old.any():
            # Keep older supplied rows, including pre-2026 weekend specials.
            if key in ("1w", "1mo"):
                previous = pd.DatetimeIndex([period_close(d, key) for d in local[old].date], tz=IST)
            else:
                clock = REGULAR[0 if key == "open" else 1]
                previous = local[old] + pd.Timedelta(clock + ":00")
            result = values.array.copy()
            result[old] = previous
            values = pd.DatetimeIndex(result)
        yield values


def bounds(idx):
    """Open and close for each provider row. Input is an IST DatetimeIndex."""
    return tuple(_lookup(idx, "open", "1d"))


def candle_ends(idx, tf, intraday):
    if tf in ("1w", "1mo", "1d"):
        return next(_lookup(idx, tf))
    if tf not in intraday:
        return idx
    start, close = bounds(idx)
    width = pd.Timedelta(minutes=intraday[tf])
    valid = (idx >= start) & (idx < close) & ((idx - start) % width == pd.Timedelta(0))
    nominal = idx + width
    return nominal.where(nominal <= close, close).where(valid, pd.NaT)
