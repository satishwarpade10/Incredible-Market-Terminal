"""Angel One SmartAPI market-data helper (Angel-only cache edition).

Credentials come ONLY from environment variables (Render dashboard -> Environment):
    ANGEL_API_KEY, ANGEL_CLIENT, ANGEL_PIN, ANGEL_TOTP_KEY

If any are missing, or any Angel call fails, every function returns None / {} so the caller can
show unavailable data. No secondary market-data provider is used.

Public API (unchanged): is_enabled, source_note, fetch_ohlcv, fetch_many

What changed vs v1 (see CHANGES.md):
  * BUG: if the scrip-master download failed, EVERY ticker lookup retried a 60s request
    (200 tickers => hours of hanging). Failures now back off for 5 minutes, and a good download is
    cached on disk for 24h so restarts on Render don't re-download ~40MB.
  * Provider history is cached on disk and refreshed incrementally.
  * Historical requests are conservatively spaced, with a cooldown for explicit rate-limit errors.
  * Each chunk re-reads the (possibly re-created) session instead of reusing a stale object.
  * Bad candles (non-positive / inconsistent OHLC) are dropped before they reach the scanner.
  * Thread-safe provider bookkeeping; globals grouped and documented.
"""
from __future__ import annotations

import json
import hashlib
import atexit
import shutil
from pathlib import Path
import codecs
import logging
import math
import re
import os
import tempfile
import threading
import time as _time
from datetime import datetime, timedelta
from typing import Callable, Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo

import pandas as pd
import requests

log = logging.getLogger("imt.angel")
if not log.handlers:  # make our messages visible in Render Logs
    _h = logging.StreamHandler()
    _h.setFormatter(logging.Formatter("%(asctime)s [angel] %(message)s"))
    log.addHandler(_h)
    log.setLevel(logging.INFO)
    log.propagate = False

IST = ZoneInfo("Asia/Kolkata")
SCRIP_MASTER_URL = "https://margincalculator.angelbroking.com/OpenAPI_File/files/OpenAPIScripMaster.json"
_ENV_NAMES = ("ANGEL_API_KEY", "ANGEL_CLIENT", "ANGEL_PIN", "ANGEL_TOTP_KEY")
_MASTER_CACHE = os.path.join(tempfile.gettempdir(), "imt_angel_nse_tokens_v2.json")
_MASTER_TTL = 24 * 3600
_MASTER_RETRY_AFTER = 300      # seconds to wait after a failed scrip-master download
_LOGIN_RETRY_AFTER = 60
_MIN_GAP_SECONDS = 1.9         # <= 32/min and ~1895/hour; stay below published limits
_BREAKER_LIMIT = 5             # consecutive failed tickers before giving up on a batch

# Public interval -> (Angel interval, max calendar days per request)
_INTERVALS = {
    "1m": ("ONE_MINUTE", 30), "3m": ("THREE_MINUTE", 60), "5m": ("FIVE_MINUTE", 100),
    "10m": ("TEN_MINUTE", 100), "15m": ("FIFTEEN_MINUTE", 200), "30m": ("THIRTY_MINUTE", 200),
    "60m": ("ONE_HOUR", 400), "1h": ("ONE_HOUR", 400),
    "1d": ("ONE_DAY", 2000),
    "1wk": ("ONE_DAY", 2000),  # fetched daily, resampled to weekly
}

# Existing scanner index symbol -> (Angel name, Angel NSE index token).
# If unavailable, no substitute prices are invented.
_INDEX_TOKENS = {
    "^NSEI": ("Nifty 50", "99926000"),
    "^NSEBANK": ("Nifty Bank", "99926009"),
    "^CNXFIN": ("Nifty Fin Service", "99926037"),
    "^CNXMIDCP": ("NIFTY MID SELECT", "99926074"),
}

# Indices without a fixed token above are looked up by NAME in Angel's scrip master at runtime
# (for ^CNXIT, ^CNXAUTO and other indices).
_INDEX_NAME_HINTS = {
    "^CNXIT": ("NIFTY IT",),
    "^CNXAUTO": ("NIFTY AUTO",),
    "^CNXPHARMA": ("NIFTY PHARMA",),
    "^CNXFMCG": ("NIFTY FMCG",),
    "^CNXMETAL": ("NIFTY METAL",),
    "^CNXENERGY": ("NIFTY ENERGY",),
    "^CNXREALTY": ("NIFTY REALTY",),
    "^CNXINFRA": ("NIFTY INFRA", "NIFTY INFRASTRUCTURE"),
    "^INDIAVIX": ("INDIA VIX", "INDIAVIX"),
}

# ----------------------------------------------------------------- shared state
_lock = threading.RLock()
_last_call = 0.0
_smart = None
_logged_in_on: Optional[str] = None
_login_failed_at = 0.0
_first_ok_logged = False
_last_error = ""
_source: Dict[str, str] = {}
_token_map: Dict[str, str] = {}
_token_map_loaded = False
_master_failed_at = 0.0


def _err(msg: str) -> None:
    global _last_error
    _last_error = str(msg)[:150]


def session():
    """The logged-in SmartConnect object (or None). Used by live_feed for the WebSocket."""
    return _login()


def is_enabled() -> bool:
    return all(os.environ.get(k) for k in _ENV_NAMES)


def source_note(ticker: str) -> str:
    t = str(ticker).strip().upper()
    with _lock:
        served = _source.get(t) == "angel"
    return "Data source: Angel One" if served else "Angel One market data unavailable"


_rate_lock = threading.Lock()


def _throttle() -> None:
    global _last_call
    with _rate_lock:
        wait = _gap_seconds - (_time.monotonic() - _last_call)
        if wait > 0:
            _time.sleep(wait)
        _last_call = _time.monotonic()

# ------------------------------------------------------------------------ login
def _login(force: bool = False):
    """Log in once per day; reuse the session for every call."""
    global _smart, _logged_in_on, _login_failed_at
    today = datetime.now(IST).strftime("%Y-%m-%d")
    with _lock:
        if _smart is not None and _logged_in_on == today and not force:
            return _smart
        if not is_enabled():
            return None
        if not force and _login_failed_at and _time.monotonic() - _login_failed_at < _LOGIN_RETRY_AFTER:
            return None  # recently failed; wait before trying again
        try:
            import pyotp
            from SmartApi import SmartConnect

            smart = SmartConnect(os.environ["ANGEL_API_KEY"])
            totp = pyotp.TOTP(os.environ["ANGEL_TOTP_KEY"]).now()
            data = smart.generateSession(os.environ["ANGEL_CLIENT"], os.environ["ANGEL_PIN"], totp)
            if not (data and data.get("status")):
                _err("login failed: " + str((data or {}).get("message")))
                log.warning("Angel login FAILED: %s", (data or {}).get("message"))
                _smart, _login_failed_at = None, _time.monotonic()
                return None
            _smart, _logged_in_on, _login_failed_at = smart, today, 0.0
            log.info("Angel One login OK")
            return _smart
        except Exception as exc:  # network, bad TOTP, library missing...
            _err("login error: " + str(exc))
            log.warning("Angel login ERROR: %s", exc)
            _smart, _login_failed_at = None, _time.monotonic()
            return None


# ------------------------------------------------------------------ token lookup
def _read_master_cache() -> Dict[str, str]:
    try:
        if _time.time() - os.path.getmtime(_MASTER_CACHE) < _MASTER_TTL:
            with open(_MASTER_CACHE, "r", encoding="utf-8") as fh:
                m = json.load(fh)
            if isinstance(m, dict) and m:
                return {str(k): str(v) for k, v in m.items()}
    except Exception:
        pass
    return {}


def _iter_master_items(chunks):
    """Incrementally decode a JSON array, keeping only one chunk/record in RAM."""
    decoder = json.JSONDecoder()
    utf8 = codecs.getincrementaldecoder("utf-8-sig")()
    buf = ""
    pos = 0
    started = False
    finished = False
    for chunk in chunks:
        if not chunk:
            continue
        buf = buf[pos:] + utf8.decode(chunk)
        pos = 0
        while True:
            while pos < len(buf) and buf[pos].isspace():
                pos += 1
            if pos == len(buf):
                break
            if not started:
                if buf[pos] != "[":
                    raise ValueError("Unexpected scrip master format")
                started = True
                pos += 1
                continue
            if buf[pos] == "]":
                finished = True
                break
            if buf[pos] == ",":
                pos += 1
                continue
            try:
                item, end = decoder.raw_decode(buf, pos)
            except json.JSONDecodeError:
                if len(buf) - pos > 2_000_000:
                    raise ValueError("Invalid or oversized scrip master record")
                break
            if not isinstance(item, dict):
                raise ValueError("Invalid scrip master record")
            pos = end
            yield item
        if finished:
            return
    if not finished:
        raise ValueError("Incomplete scrip master download")


def _load_token_map() -> None:
    """symbol like 'RELIANCE' -> NSE equity token, from Angel's scrip master (cached, with back-off)."""
    global _token_map_loaded, _master_failed_at
    with _lock:
        if _token_map_loaded:
            return
        if _master_failed_at and _time.monotonic() - _master_failed_at < _MASTER_RETRY_AFTER:
            return  # don't hammer a failing download on every ticker
        cached = _read_master_cache()
        if cached:
            _token_map.update(cached)
            _token_map_loaded = True
            log.info("Angel scrip master loaded from cache: %d NSE equities", len(cached))
            return
        try:
            m: Dict[str, str] = {}
            # Do not load the entire multi-exchange instrument master into a
            # Python list of dictionaries on a memory-constrained instance.
            with requests.get(SCRIP_MASTER_URL, timeout=(5, 25), stream=True) as resp:
                resp.raise_for_status()
                for r in _iter_master_items(resp.iter_content(chunk_size=65536)):
                    if r.get("exch_seg") != "NSE":
                        continue
                    sym = str(r.get("symbol", ""))
                    if sym.endswith("-EQ"):
                        m[sym[:-3].upper()] = str(r["token"])
                    elif str(r.get("token", "")).startswith("99926"):
                        m["IDX:" + sym.upper()] = f"{r['token']}|{sym}"
            if not m:
                raise ValueError("scrip master contained no NSE equities")
            _token_map.update(m)
            _token_map_loaded, _master_failed_at = True, 0.0
            try:
                fd, tmp = tempfile.mkstemp(prefix="imt_angel_", suffix=".json", dir=os.path.dirname(_MASTER_CACHE))
                try:
                    with os.fdopen(fd, "w", encoding="utf-8") as fh:
                        json.dump(m, fh)
                    os.replace(tmp, _MASTER_CACHE)
                finally:
                    if os.path.exists(tmp):
                        os.unlink(tmp)
            except Exception:
                pass
            log.info("Angel scrip master downloaded: %d NSE equities", len(m))
        except Exception as exc:
            _master_failed_at = _time.monotonic()
            _err("scrip master unavailable: " + str(exc))
            log.warning("Could not load Angel scrip master (retry in %ds): %s", _MASTER_RETRY_AFTER, exc)


def _token_for(ticker: str) -> Optional[Tuple[str, str]]:
    """'RELIANCE.NS' -> ('RELIANCE-EQ', '2885'); main indices via _INDEX_TOKENS; else None."""
    t = str(ticker).strip().upper()
    if t in _INDEX_TOKENS:
        return _INDEX_TOKENS[t]
    if t in _INDEX_NAME_HINTS:
        _load_token_map()
        for name in _INDEX_NAME_HINTS[t]:
            hit = _token_map.get("IDX:" + name)
            if hit and "|" in hit:
                tok, angel_name = hit.split("|", 1)
                return (angel_name, tok)
        return None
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


# ----------------------------------------------------------------------- candles
def _is_auth_error(message: str, code: str = "") -> bool:
    msg = str(message).lower()
    return str(code).upper() in {"AG8001", "AG8002", "AG8003"} or any(x in msg for x in (
        "invalid jwt", "invalid auth token", "invalid access token", "invalid session",
        "session expired", "token expired", "jwt expired", "unauthorized", "not authenticated"))


def _report_history_issue(category, interval, token, code=""):
    """Log safe diagnostic fields only, never credentials or raw SDK payloads."""
    safe_code = str(code).upper()
    if not re.fullmatch(r"[A-Z]{0,4}[0-9]{3,6}", safe_code):
        safe_code = "NONE"
    safe_token = str(token) if str(token).isdigit() else "unknown"
    log.warning("ANGEL_DIAG category=%s interval=%s token=%s code=%s",
                category, interval, safe_token, safe_code)


def _classify_history_error(message, code=""):
    text = str(message).lower()
    if _is_rate_error(message, code):
        return "RATE_LIMIT"
    if _is_auth_error(message, code):
        return "AUTHENTICATION"
    if any(x in text for x in ("invalid symbol", "invalid token", "symboltoken", "instrument")):
        return "SYMBOL_OR_TOKEN"
    if any(x in text for x in ("fromdate", "todate", "date range", "invalid interval")):
        return "DATE_OR_INTERVAL"
    if any(x in text for x in ("403", "forbidden", "access denied")):
        return "ACCESS_DENIED"
    if any(x in text for x in ("timeout", "timed out", "connection", "network")):
        return "NETWORK"
    return "PROVIDER_ERROR"


def _renew_session(previous):
    # If another caller already renewed the session, reuse it instead of
    # invalidating its fresh token with another login.
    with _lock:
        if _smart is not None and _smart is not previous:
            return _smart
        if _login_failed_at and _time.monotonic() - _login_failed_at < _LOGIN_RETRY_AFTER:
            return None
        return _login(force=True)


_candle_call_lock = threading.RLock()
_rate_block_until = 0.0
_RATE_MAX_WAIT = 75          # longest we will sleep for a rate cooldown inside one call
_RATE_RETRIES = 2            # cooldown-and-retry attempts per request before giving up
_gap_seconds = _MIN_GAP_SECONDS   # adaptive spacing; widened after each rate response
_GAP_MAX = 4.0
_consec_rate = 0              # quota refusals in a row (reset by any successful call)
_LONG_COOLDOWN = 300         # quiet period after repeated refusals


def _is_rate_error(message, code=""):
    text = str(message).lower()
    return str(code).upper() == "AB1021" or any(x in text for x in (
        "rate limit", "exceeding access rate", "access rate", "too many requests", "429"))


def _safe_msg(message, limit=90):
    """Printable, length-capped provider text for logs. Never log params or credentials."""
    return re.sub(r"[^A-Za-z0-9 .,:;_()/-]", "", str(message))[:limit]


def _note_rate_limit(a_interval, token, message, code=""):
    """Record a quota response; repeated refusals trigger a long quiet period."""
    global _rate_block_until, _gap_seconds, _consec_rate
    _consec_rate += 1
    _gap_seconds = min(_GAP_MAX, _gap_seconds + 0.5)
    cooldown = 60 if _consec_rate < 2 else _LONG_COOLDOWN
    _rate_block_until = _time.monotonic() + cooldown
    log.warning("Angel quota response interval=%s token=%s code=%s msg='%s' -> cooldown %ds (refusal #%d), spacing %.1fs",
                a_interval, token if str(token).isdigit() else "unknown",
                str(code).upper() or "NONE", _safe_msg(message), cooldown, _consec_rate, _gap_seconds)


def rate_limited_until() -> Optional[str]:
    """IST HH:MM when requests resume, or None if not rate-limited (for UI messages)."""
    remaining = _rate_block_until - _time.monotonic()
    if remaining <= 0:
        return None
    return (datetime.now(IST) + timedelta(seconds=remaining)).strftime("%H:%M")


def _wait_for_cooldown() -> bool:
    """Sleep out an active rate cooldown (bounded). False if it is too long to wait."""
    remaining = _rate_block_until - _time.monotonic()
    if remaining <= 0:
        return True
    if remaining > _RATE_MAX_WAIT:
        return False
    _time.sleep(remaining + 0.5)
    return True


def _candles(exchange: str, token: str, a_interval: str, start: datetime, end: datetime):
    """Throttled historical call. Rate responses wait out the cooldown and retry;
    only explicit auth errors trigger a re-login."""
    params = {"exchange": exchange, "symboltoken": token, "interval": a_interval,
              "fromdate": start.strftime("%Y-%m-%d %H:%M"), "todate": end.strftime("%Y-%m-%d %H:%M")}
    global _consec_rate
    relogged = False
    rate_hits = 0
    attempt = 0
    with _candle_call_lock:
        smart = _login()
        if smart is None:
            _report_history_issue("LOGIN_UNAVAILABLE", a_interval, token)
            return None
        while attempt < 3:
            if not _wait_for_cooldown():
                return None
            _throttle()
            try:
                resp = smart.getCandleData(params)
                msg, code = "", ""
                if isinstance(resp, dict) and not resp.get("status"):
                    msg = str(resp.get("message", ""))
                    code = str(resp.get("errorcode", ""))
                elif not isinstance(resp, dict):
                    msg = "Invalid reply"
            except Exception as exc:
                resp, msg, code = None, str(exc), ""
                _err("candle call error: " + msg)
            if isinstance(resp, dict) and resp.get("status"):
                data = resp.get("data")
                if not data:
                    _report_history_issue("EMPTY_RESPONSE", a_interval, token)
                elif not isinstance(data, list):
                    _report_history_issue("INVALID_RESPONSE_FORMAT", a_interval, token)
                    return None
                _consec_rate = 0
                return data  # no candles is not a login failure
            category = _classify_history_error(msg, code)
            _report_history_issue(category, a_interval, token, code)
            if category != "RATE_LIMIT":
                log.warning("Angel history error category=%s msg='%s'", category, _safe_msg(msg))
            if _is_rate_error(msg, code):
                _note_rate_limit(a_interval, token, msg, code)
                rate_hits += 1
                if rate_hits > _RATE_RETRIES or _consec_rate >= 2:
                    return None
                continue          # does not consume a normal attempt; cooldown is waited above
            if _is_auth_error(msg, code) and not relogged:
                relogged, smart = True, _renew_session(smart)
                if smart is None:
                    return None
                continue
            _err("angel replied: " + msg[:100])
            attempt += 1
            if attempt >= 2 or not any(x in msg.lower() for x in ("rate", "limit", "timeout", "temporar", "busy", "try again", "connection")):
                return None
            _time.sleep(0.7)
    return None


def _to_frame(rows: List[list]) -> Optional[pd.DataFrame]:
    df = pd.DataFrame(rows, columns=["ts", "Open", "High", "Low", "Close", "Volume"])
    df.index = pd.to_datetime(df.pop("ts"), utc=True)  # Angel sends +05:30 offsets
    for c in df.columns:
        df[c] = pd.to_numeric(df[c], errors="coerce")
    df = df.dropna(subset=["Open", "High", "Low", "Close"])
    ok = (df[["Open", "High", "Low", "Close"]] > 0).all(axis=1) & (df["High"] >= df["Low"])
    df = df[ok]
    df = df[~df.index.duplicated(keep="last")].sort_index()
    return df if not df.empty else None


# Cache is process-local on disk, not a growing collection of DataFrames in RAM.
# Each file holds closed candles only, and is replaced atomically. Cache is rebuilt
# after restart. No executable/pickle serialization is used.
_HISTORY_LOCK = threading.RLock()
_HISTORY_DIR = Path(tempfile.mkdtemp(prefix="imt_angel_history_"))
atexit.register(shutil.rmtree, _HISTORY_DIR, ignore_errors=True)
_HISTORY_MAX_BYTES = 96 * 1024 * 1024
_HISTORY_MAX_FILES = 1000
_HISTORY_RETRY_SECONDS = 60
_HISTORY_MINUTES = {"1m":1,"3m":3,"5m":5,"10m":10,"15m":15,"30m":30,"60m":60,"1h":60}
_COLS = ["Open", "High", "Low", "Close", "Volume"]


def _closed_end(index, interval):
    idx = pd.DatetimeIndex(index)
    idx = idx.tz_localize(IST) if idx.tz is None else idx.tz_convert(IST)
    close = idx.normalize() + pd.Timedelta(hours=15, minutes=30)
    if interval == "1d":
        return close
    nominal = idx + pd.Timedelta(minutes=_HISTORY_MINUTES[interval])
    return nominal.where(nominal <= close, close)


def _expected_end(interval, now):
    day = now.normalize()
    start = day + pd.Timedelta(hours=9, minutes=15)
    close = day + pd.Timedelta(hours=15, minutes=30)
    if now.weekday() < 5:
        if now >= close:
            return close
        if interval != "1d" and now >= start:
            size = pd.Timedelta(minutes=_HISTORY_MINUTES[interval])
            count = int((now - start) // size)
            if count:
                return start + count * size
    day -= pd.Timedelta(days=1)
    while day.weekday() >= 5:
        day -= pd.Timedelta(days=1)
    return day + pd.Timedelta(hours=15, minutes=30)


def _cache_path(ticker, token, interval, days):
    key = hashlib.sha256(f"{ticker}|{token}|{interval}|{days}".encode()).hexdigest()
    return _HISTORY_DIR / (key + ".csv.gz")


def _read_history(path):
    try:
        df = pd.read_csv(path, compression="gzip", index_col=0)
        df.index = pd.to_datetime(df.index, utc=True).tz_convert(IST)
        return df[_COLS].sort_index()
    except (OSError, ValueError, KeyError, pd.errors.ParserError):
        return None


def _write_history(path, frame):
    tmp = path.with_suffix(".tmp")
    try:
        frame.to_csv(tmp, compression="gzip")
        os.replace(tmp, path)
        files = [(p.stat().st_mtime, p.stat().st_size, p) for p in _HISTORY_DIR.glob("*.csv.gz")]
        total = sum(size for _, size, _ in files)
        count = len(files)
        for _, size, p in sorted(files):
            if total <= _HISTORY_MAX_BYTES and count <= _HISTORY_MAX_FILES:
                break
            p.unlink(missing_ok=True)
            total -= size
            count -= 1
    except OSError as exc:
        log.warning("Angel history cache write unavailable: %s", type(exc).__name__)
    finally:
        tmp.unlink(missing_ok=True)


# Bound retry metadata independently of cache files.
_history_attempts = {}


def _fetch_raw_history(ticker, token, interval, days, a_interval, max_days):
    with _HISTORY_LOCK:
        now = pd.Timestamp.now(tz=IST)
        expected = _expected_end(interval, now)
        start = (now - pd.Timedelta(days=days)).normalize()
        path = _cache_path(ticker, token, interval, days)
        cached = _read_history(path)
        if cached is not None:
            cached = cached.loc[(cached.index >= start) & (_closed_end(cached.index, interval) <= now)]
            if cached.empty:
                cached = None
        if cached is not None and _closed_end(cached.index[-1:], interval)[-1] >= expected:
            return cached
        last_attempt = _history_attempts.get(path, 0)
        if last_attempt and _time.monotonic() - last_attempt < _HISTORY_RETRY_SECONDS:
            return cached
        if len(_history_attempts) >= 1500:
            oldest = min(_history_attempts, key=_history_attempts.get)
            _history_attempts.pop(oldest, None)
        _history_attempts[path] = _time.monotonic()
        # Overlap the last cached bar to permit provider corrections. Fetch a full
        # window only on the first request, not once per customer or scan.
        query_start = cached.index[-1] if cached is not None else start
        cursor = query_start.tz_localize(None).to_pydatetime()
        end = now.tz_localize(None).to_pydatetime()
        rows = []
        failed = False
        while cursor < end:
            chunk_end = min(cursor + timedelta(days=max_days - 1), end)
            data = _candles("NSE", token, a_interval, cursor, chunk_end)
            if data is None:
                failed = True
                break
            rows.extend(data)
            cursor = chunk_end + timedelta(minutes=1)
        # Never cache a partially downloaded multi-chunk history as a complete window.
        if failed:
            log.warning("Angel history request failed for %s %s; using actual cached closed candles if available", ticker, interval)
            return cached
        fresh = _to_frame(rows) if rows else None
        if fresh is not None:
            fresh.index = fresh.index.tz_convert(IST)
            fresh = fresh.loc[_closed_end(fresh.index, interval) <= now]
        if fresh is not None and not fresh.empty:
            combined = pd.concat([cached, fresh]) if cached is not None else fresh
            combined = combined.loc[~combined.index.duplicated(keep="last")].sort_index()
            combined = combined.loc[combined.index >= start, _COLS]
            _write_history(path, combined)
            return combined
        return cached


def fetch_ohlcv(ticker: str, interval: str, period: str,
                normalizer: Optional[Callable[[pd.DataFrame], pd.DataFrame]] = None) -> Optional[pd.DataFrame]:
    """Angel One closed OHLCV, with genuine older cached candles if a refresh fails."""
    global _first_ok_logged
    try:
        if not is_enabled():
            return None
        tf = str(interval).lower()
        raw_tf = {"1wk":"1d", "1w":"1d", "1mo":"1d", "1h":"60m"}.get(tf, tf)
        spec = _INTERVALS.get(raw_tf)
        days = _period_to_days(period)
        info = _token_for(ticker)
        if not (spec and days and info):
            _err(f"{ticker}: no Angel token or unsupported interval/period ({interval}/{period})")
            log.warning("ANGEL_DIAG category=%s ticker=%s interval=%s period=%s",
                        "TOKEN_UNAVAILABLE" if not info else "UNSUPPORTED_INTERVAL_OR_PERIOD", ticker, interval, period)
            return None
        df = _fetch_raw_history(ticker, info[1], raw_tf, days, *spec)
        if df is None or df.empty:
            return None
        if not _first_ok_logged:
            _first_ok_logged = True
            log.info("Angel data OK: %s %s -> %d candles", ticker, interval, len(df))
        with _lock:
            _source[str(ticker).strip().upper()] = "angel"
        if tf in {"1wk", "1w", "1mo"}:
            rule = "MS" if tf == "1mo" else "W-MON"
            df = df.resample(rule, label="left", closed="left").agg(
                {"Open":"first", "High":"max", "Low":"min", "Close":"last", "Volume":"sum"}
            ).dropna(subset=["Open", "High", "Low", "Close"])
        return normalizer(df) if normalizer else df
    except Exception as exc:
        log.warning("ANGEL_DIAG category=LOCAL_PROCESSING_ERROR ticker=%s interval=%s period=%s exception=%s", ticker, interval, period, type(exc).__name__)
        # Show source location without dumping potentially sensitive provider data.
        import traceback
        for frame in traceback.extract_tb(exc.__traceback__)[-3:]:
            log.warning("ANGEL_DIAG location=%s:%s function=%s", os.path.basename(frame.filename), frame.lineno, frame.name)
        return None


def fetch_many(tickers: List[str], interval: str, period: str,
               normalizer: Optional[Callable[[pd.DataFrame], pd.DataFrame]] = None) -> Dict[str, pd.DataFrame]:
    """All requested symbols, one provider; unsupported symbols do not stop the scan."""
    out = {}
    if not is_enabled():
        return out
    rate_misses = 0
    if rate_limited_until():
        log.warning("Angel %s: skipped, rate-limited until %s IST", interval, rate_limited_until())
        return out
    for ticker in dict.fromkeys(tickers):
        before = _rate_block_until
        df = fetch_ohlcv(ticker, interval, period, normalizer)
        if df is not None and not df.empty:
            out[ticker] = df
            rate_misses = 0
        elif _rate_block_until != before:      # this symbol hit the quota again
            rate_misses += 1
            if rate_misses >= 3:               # quota is exhausted: stop instead of stalling the request
                log.warning("Angel %s: stopping batch after repeated quota responses (%d/%d done)",
                            interval, len(out), len(set(tickers)))
                break
    log.info("Angel %s: returned %d/%d requested symbols", interval, len(out), len(set(tickers)))
    if not out and tickers:
        log.warning("ANGEL_DIAG category=ZERO_COVERAGE interval=%s requested=%d rate_cooldown=%s login_cooldown=%s",
                    interval, len(set(tickers)), _time.monotonic() < _rate_block_until,
                    bool(_login_failed_at and _time.monotonic() - _login_failed_at < _LOGIN_RETRY_AFTER))
    return out
