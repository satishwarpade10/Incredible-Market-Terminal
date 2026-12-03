"""Angel One SmartAPI market-data helper.

Credentials are read ONLY from environment variables (set them in the Render
dashboard under Environment):

    ANGEL_API_KEY, ANGEL_CLIENT, ANGEL_PIN, ANGEL_TOTP_KEY

If any are missing, or any Angel call fails, every function returns None / {}
so the caller can fall back to Yahoo Finance. Nothing here ever raises into
the Streamlit app.
"""
from __future__ import annotations

import logging
import math
import os
import threading
import time as _time
from datetime import datetime, timedelta
from typing import Callable, Dict, List, Optional
from zoneinfo import ZoneInfo

import pandas as pd
import requests

log = logging.getLogger("imt.angel")
IST = ZoneInfo("Asia/Kolkata")

SCRIP_MASTER_URL = (
    "https://margincalculator.angelbroking.com/OpenAPI_File/files/OpenAPIScripMaster.json"
)

# Yahoo-style interval -> (Angel interval, max calendar days per request)
_INTERVALS = {
    "1m": ("ONE_MINUTE", 30),
    "3m": ("THREE_MINUTE", 60),
    "5m": ("FIVE_MINUTE", 100),
    "10m": ("TEN_MINUTE", 100),
    "15m": ("FIFTEEN_MINUTE", 200),
    "30m": ("THIRTY_MINUTE", 200),
    "60m": ("ONE_HOUR", 400),
    "1h": ("ONE_HOUR", 400),
    "1d": ("ONE_DAY", 2000),
    "1wk": ("ONE_DAY", 2000),  # fetched daily, resampled to weekly
}

_MIN_GAP_SECONDS = 0.4  # Angel allows about 3 historical calls per second
_lock = threading.RLock()
_last_call = 0.0
_smart = None
_logged_in_on: Optional[str] = None
_token_map: Dict[str, str] = {}
_token_map_loaded = False


def is_enabled() -> bool:
    return all(
        os.environ.get(k)
        for k in ("ANGEL_API_KEY", "ANGEL_CLIENT", "ANGEL_PIN", "ANGEL_TOTP_KEY")
    )


def _throttle() -> None:
    global _last_call
    with _lock:
        wait = _MIN_GAP_SECONDS - (_time.monotonic() - _last_call)
        if wait > 0:
            _time.sleep(wait)
        _last_call = _time.monotonic()


def _login(force: bool = False):
    """Log in once per day; reuse the session for every call."""
    global _smart, _logged_in_on
    today = datetime.now(IST).strftime("%Y-%m-%d")
    with _lock:
        if _smart is not None and _logged_in_on == today and not force:
            return _smart
        if not is_enabled():
            return None
        try:
            import pyotp
            from SmartApi import SmartConnect

            smart = SmartConnect(os.environ["ANGEL_API_KEY"])
            totp = pyotp.TOTP(os.environ["ANGEL_TOTP_KEY"]).now()
            data = smart.generateSession(
                os.environ["ANGEL_CLIENT"], os.environ["ANGEL_PIN"], totp
            )
            if not (data and data.get("status")):
                log.warning("Angel login failed: %s", (data or {}).get("message"))
                _smart = None
                return None
            _smart, _logged_in_on = smart, today
            log.info("Angel One login OK")
            return _smart
        except Exception as exc:  # network, bad TOTP, library missing...
            log.warning("Angel login error: %s", exc)
            _smart = None
            return None


def _load_token_map() -> None:
    """symbol like 'RELIANCE' -> NSE equity token, from Angel's scrip master."""
    global _token_map_loaded
    with _lock:
        if _token_map_loaded:
            return
        try:
            rows = requests.get(SCRIP_MASTER_URL, timeout=60).json()
            m: Dict[str, str] = {}
            for r in rows:
                if r.get("exch_seg") == "NSE" and str(r.get("symbol", "")).endswith("-EQ"):
                    m[r["symbol"][:-3].upper()] = str(r["token"])
            if m:
                _token_map.update(m)
                _token_map_loaded = True
                log.info("Angel scrip master loaded: %d NSE equities", len(m))
        except Exception as exc:
            log.warning("Could not load Angel scrip master: %s", exc)


def _token_for(ticker: str) -> Optional[tuple]:
    """'RELIANCE.NS' -> ('RELIANCE-EQ', '2885'); None for indices/unknown."""
    t = str(ticker).strip().upper()
    if t.startswith("^") or not t.endswith(".NS"):
        return None
    base = t[:-3]
    _load_token_map()
    tok = _token_map.get(base)
    return (f"{base}-EQ", tok) if tok else None


def _period_to_days(period: str) -> Optional[int]:
    p = str(period).strip().lower()
    try:
        if p.endswith("mo"):
            return int(p[:-2]) * 31
        if p.endswith("y"):
            return int(p[:-1]) * 366
        if p.endswith("d"):
            return math.ceil(int(p[:-1]) * 7 / 5) + 1  # trading days -> calendar days
    except ValueError:
        pass
    return None


def _candles(smart, exchange: str, token: str, a_interval: str, start: datetime, end: datetime):
    """One getCandleData call with throttle, 1 retry, and 1 re-login on token errors."""
    params = {
        "exchange": exchange,
        "symboltoken": token,
        "interval": a_interval,
        "fromdate": start.strftime("%Y-%m-%d %H:%M"),
        "todate": end.strftime("%Y-%m-%d %H:%M"),
    }
    relogged = False
    for attempt in range(3):
        _throttle()
        try:
            resp = smart.getCandleData(params)
        except Exception as exc:  # empty/invalid reply, rate limit, network
            log.debug("getCandleData attempt %d failed: %s", attempt + 1, exc)
            _time.sleep(1.0 * (attempt + 1))
            continue
        if resp and resp.get("status") and resp.get("data") is not None:
            return resp["data"]
        msg = str((resp or {}).get("message", "")).lower()
        if ("token" in msg or "session" in msg) and not relogged:
            relogged = True
            smart = _login(force=True)
            if smart is None:
                return None
            continue
        _time.sleep(1.0 * (attempt + 1))
    return None


def fetch_ohlcv(
    ticker: str,
    interval: str,
    period: str,
    normalizer: Optional[Callable[[pd.DataFrame], pd.DataFrame]] = None,
) -> Optional[pd.DataFrame]:
    """Return an OHLCV frame (Open/High/Low/Close/Volume, IST index) or None."""
    try:
        if not is_enabled():
            return None
        spec = _INTERVALS.get(str(interval).lower())
        days = _period_to_days(period)
        info = _token_for(ticker)
        if not (spec and days and info):
            return None
        smart = _login()
        if smart is None:
            return None

        a_interval, max_days = spec
        symbol, token = info
        end = datetime.now(IST).replace(tzinfo=None)
        start = end - timedelta(days=days)

        rows: List[list] = []
        chunk_start = start
        while chunk_start < end:
            chunk_end = min(chunk_start + timedelta(days=max_days - 1), end)
            data = _candles(smart, "NSE", token, a_interval, chunk_start, chunk_end)
            if data is None:
                return None
            rows.extend(data)
            chunk_start = chunk_end + timedelta(minutes=1)

        if not rows:
            return None
        df = pd.DataFrame(rows, columns=["ts", "Open", "High", "Low", "Close", "Volume"])
        df.index = pd.to_datetime(df.pop("ts"), utc=True)  # Angel sends +05:30 offsets
        df = df[~df.index.duplicated(keep="last")].sort_index()

        if str(interval).lower() == "1wk":
            ist = df.copy()
            ist.index = ist.index.tz_convert(IST)
            df = ist.resample("W-MON", label="left", closed="left").agg(
                {"Open": "first", "High": "max", "Low": "min", "Close": "last", "Volume": "sum"}
            ).dropna(subset=["Open", "High", "Low", "Close"])

        return normalizer(df) if normalizer else df
    except Exception as exc:
        log.warning("Angel fetch failed for %s (%s,%s): %s", ticker, interval, period, exc)
        return None


def fetch_many(
    tickers: List[str],
    interval: str,
    period: str,
    normalizer: Optional[Callable[[pd.DataFrame], pd.DataFrame]] = None,
) -> Dict[str, pd.DataFrame]:
    """Fetch several tickers one by one (throttled). Failed ones are simply omitted."""
    out: Dict[str, pd.DataFrame] = {}
    for t in tickers:
        df = fetch_ohlcv(t, interval, period, normalizer)
        if df is not None and not df.empty:
            out[t] = df
    return out
