"""Angel One SmartAPI market-data helper (v2).

Credentials come ONLY from environment variables (Render dashboard -> Environment):
    ANGEL_API_KEY, ANGEL_CLIENT, ANGEL_PIN, ANGEL_TOTP_KEY

If any are missing, or any Angel call fails, every function returns None / {} so the caller can
fall back to Yahoo Finance. Nothing here ever raises into the Streamlit app.

Public API (unchanged): is_enabled, source_note, fetch_ohlcv, fetch_many

What changed vs v1 (see CHANGES.md):
  * BUG: if the scrip-master download failed, EVERY ticker lookup retried a 60s request
    (200 tickers => hours of hanging). Failures now back off for 5 minutes, and a good download is
    cached on disk for 24h so restarts on Render don't re-download ~40MB.
  * All new batch histories prefer Angel until quota/cooldown; symbol-specific failures
    fall back individually. All attempts share conservative rolling limits.
  * Each chunk re-reads the (possibly re-created) session instead of reusing a stale object.
  * Bad candles (non-positive / inconsistent OHLC) are dropped before they reach the scanner.
  * Thread-safe provider bookkeeping; globals grouped and documented.
"""
from __future__ import annotations

import json
import codecs
import re
from collections import deque
import logging
import math
import os
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
import time as _time
from datetime import datetime, timedelta
from typing import Callable, Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo

import pandas as pd
import requests
import scanner_engine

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
# SmartAPI getCandleData: documented 2/sec, 40/min, 2000/hour.
# Leave headroom; no configuration or credentials changes required.
_MIN_GAP_SECONDS = 1.1
_HISTORY_WINDOWS = ((1.0, 1), (60.0, 30), (3600.0, 1500))
_RATE_COOLDOWN_SECONDS = 300.0
_RATE_MAX_COOLDOWN_SECONDS = 1800.0

# Yahoo-style interval -> (Angel interval, max calendar days per request)
_INTERVALS = {
    "1m": ("ONE_MINUTE", 30), "3m": ("THREE_MINUTE", 60), "5m": ("FIVE_MINUTE", 100),
    "10m": ("TEN_MINUTE", 100), "15m": ("FIFTEEN_MINUTE", 200), "30m": ("THIRTY_MINUTE", 200),
    "60m": ("ONE_HOUR", 400), "1h": ("ONE_HOUR", 400),
    "1d": ("ONE_DAY", 2000),
    "1wk": ("ONE_DAY", 2000),  # fetched daily, resampled to weekly
}

# Yahoo index symbol -> (Angel name, Angel NSE index token). A wrong token just means Angel returns
# nothing and the app silently falls back to Yahoo for that index.
_INDEX_TOKENS = {
    "^NSEI": ("Nifty 50", "99926000"),
    "^NSEBANK": ("Nifty Bank", "99926009"),
    "^CNXFIN": ("Nifty Fin Service", "99926037"),
    "^CNXMIDCP": ("NIFTY MID SELECT", "99926074"),
}

# Indices without a fixed token above are looked up by NAME in Angel's scrip master at runtime
# (so ^CNXIT, ^CNXAUTO ... use Angel instead of silently falling back to Yahoo).
_INDEX_NAME_HINTS = {
    "^CNXIT": ("NIFTY IT",),
    "^CNXAUTO": ("NIFTY AUTO",),
    "^CNXPHARMA": ("NIFTY PHARMA",),
    "^CNXFMCG": ("NIFTY FMCG",),
    "^CNXMETAL": ("NIFTY METAL",),
}

# ----------------------------------------------------------------- shared state
_lock = threading.RLock()
_last_call = None
_throttle_lock = threading.Lock()
_history_calls = deque()
_history_blocked_until = 0.0
_rate_rejections = deque()

_last_quota_log = None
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


def history_enabled() -> bool:
    """Cash historical candles use Yahoo; WebSocket login is independent."""
    return False


def source_note(ticker: str) -> str:
    """One line for the page: which provider served this ticker, and why not Angel."""
    t = str(ticker).strip().upper()
    with _lock:
        if _source.get(t) == "angel":
            return "Data source: Angel One \u2705"
        why = _last_error
    missing = [k for k in _ENV_NAMES if not os.environ.get(k)]
    if missing:
        return "Data source: Yahoo Finance \u26a0\ufe0f (Angel One off: missing variables " + ", ".join(missing) + ")"
    return "Data source: Yahoo Finance \u26a0\ufe0f (Angel One issue: " + (why or "Angel was not used for this symbol/interval") + ")"


def _safe_text(value, limit=500):
    """Log only selected diagnostic fields, never request headers or credentials."""
    text = "" if value is None else str(value)
    for name in _ENV_NAMES:
        secret = os.environ.get(name, "")
        if secret:
            text = text.replace(secret, "[REDACTED]")
    text = re.sub(r"(?i)bearer\s+[A-Za-z0-9._~+/-]+=*", "Bearer [REDACTED]", text)
    text = re.sub(r"[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}", "[REDACTED JWT]", text)
    text = re.sub(r"(?i)([\"']?(?:authorization|x-privatekey|api[_ -]?key|jwt[_ -]?token|refresh[_ -]?token|feed[_ -]?token|access[_ -]?token|password|pin|totp|client[_ -]?code)[\"']?\s*[:=]\s*)(?:[\"'][^\"']*[\"']|[^,;\s}]+)", r"\1[REDACTED]", text)
    return text.replace("\r", " ").replace("\n", " ")[:limit]


def _quota_log(now, reason, wait):
    global _last_quota_log
    if _last_quota_log is None or now - _last_quota_log >= 15:
        _last_quota_log = now
        log.warning("ANGEL HISTORY QUOTA time_ist=%s endpoint=getCandleData reason=%s retry_in=%.1fs; using existing fallback",
                    datetime.now(IST).isoformat(timespec="seconds"), reason, max(0, wait))


def _long_quota_locked(now):
    """Return the blocking reason and wait; caller holds _throttle_lock."""
    while _history_calls and now - _history_calls[0] >= 3600.0:
        _history_calls.popleft()
    if now < _history_blocked_until:
        return "provider cooldown", _history_blocked_until - now
    blocks = []
    for window, cap in _HISTORY_WINDOWS[1:]:
        recent = [t for t in _history_calls if now - t < window]
        if len(recent) >= cap:
            blocks.append((f"local {int(window)}s limit ({cap})", recent[-cap] + window - now))
    return max(blocks, key=lambda x: x[1]) if blocks else ("", 0.0)


def history_quota_wait():
    """Seconds until another minute/hour/cooldown permit is available.

    Advisory only; every actual API attempt must still call _throttle().
    """
    with _throttle_lock:
        return _long_quota_locked(_time.monotonic())[1]


def _throttle() -> bool:
    """Count all historical attempts and retries across threads; fail fast at longer limits."""
    global _last_call
    while True:
        with _throttle_lock:
            now = _time.monotonic()
            reason, blocked = _long_quota_locked(now)
            if blocked > 0:
                _quota_log(now, reason, blocked)
                return False
            wait = 0.0 if _last_call is None else max(0.0, _MIN_GAP_SECONDS - (now - _last_call))
            window, cap = _HISTORY_WINDOWS[0]
            recent = [t for t in _history_calls if now - t < window]
            if len(recent) >= cap:
                wait = max(wait, recent[-cap] + window - now)
            if wait <= 0.000001:
                _last_call = now
                _history_calls.append(now)
                return True
        _time.sleep(wait + 0.001)


def _rate_error(message, code="", http_status=None):
    msg = str(message).lower()
    return str(http_status) in {"403", "429"} or str(code).strip() in {"403", "429"} or any(
        term in msg for term in ("rate limit", "rate-limit", "rate exceeded", "exceeding access rate",
                                 "exceeding rate", "access rate", "too many requests", "throttl", "429", "403 forbidden",
                                 "access denied", "access rate exceeded"))


def _rate_cooldown():
    global _history_blocked_until
    with _throttle_lock:
        now = _time.monotonic()
        while _rate_rejections and now - _rate_rejections[0] >= 3600:
            _rate_rejections.popleft()
        # Multiple already-in-flight failures are one rejection incident.
        if now >= _history_blocked_until:
            _rate_rejections.append(now)
            delay = min(_RATE_MAX_COOLDOWN_SECONDS,
                        _RATE_COOLDOWN_SECONDS * (2 ** min(len(_rate_rejections)-1, 3)))
            _history_blocked_until = now + delay
        _quota_log(now, "provider rate/403/429 response", _history_blocked_until - now)


def _history_error(params, ticker, *, kind, status=None, code="", message="", http_status=None, data_count=None):
    """Diagnostic equivalent of the safe SmartAPI response fields for support."""
    log.warning("ANGEL HISTORY ERROR time_ist=%s endpoint=getCandleData kind=%s symbol=%s exchange=%s token=%s interval=%s from=%s to=%s status=%s errorcode=%s http_status=%s data_count=%s message=%s",
                datetime.now(IST).isoformat(timespec="milliseconds"), kind,
                _safe_text(ticker, 80), params["exchange"], params["symboltoken"], params["interval"],
                params["fromdate"], params["todate"], _safe_text(status), _safe_text(code),
                _safe_text(http_status), data_count, _safe_text(message))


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


def _candles(exchange: str, token: str, a_interval: str, start: datetime, end: datetime, ticker: str = ""):
    """Count every attempt; never retry a provider rate-limit response immediately."""
    # Stock/cash history stays on Yahoo. Exact daily option premium uses the
    # separate NFO ONE_DAY endpoint; no other Angel historical requests.
    if not history_enabled() and not (exchange == "NFO" and a_interval == "ONE_DAY" and str(token).isdigit()):
        return None
    params = {"exchange": exchange, "symboltoken": token, "interval": a_interval,
              "fromdate": start.strftime("%Y-%m-%d %H:%M"), "todate": end.strftime("%Y-%m-%d %H:%M")}
    relogged = False
    smart = _login()
    if smart is None:
        return None
    for attempt in range(3):
        if not _throttle():
            _err("historical API quota/cooldown; using fallback")
            return None
        try:
            resp = smart.getCandleData(params)
        except Exception as exc:
            msg = str(exc)
            response = getattr(exc, "response", None)
            http_status = getattr(response, "status_code", None) if response is not None else None
            code = getattr(exc, "code", "")
            _history_error(params, ticker, kind=type(exc).__name__, code=code, message=msg, http_status=http_status)
            _err("candle call error: " + _safe_text(msg, 100))
            if _rate_error(msg, code, http_status):
                _rate_cooldown()
                return None
            if _is_auth_error(msg, code) and not relogged:
                relogged = True
                with _candle_call_lock:
                    smart = _renew_session(smart)
                if smart is None:
                    return None
                continue
            if attempt >= 1:
                return None
            _time.sleep(0.5)
            continue
        if isinstance(resp, dict) and resp.get("status"):
            data = resp.get("data")
            if not data:
                _history_error(params, ticker, kind="empty_data", status=resp.get("status"),
                               code=resp.get("errorcode", ""), message=resp.get("message", ""), data_count=0)
            return data  # preserve original successful/empty response behaviour
        msg = str((resp or {}).get("message", "")) if isinstance(resp, dict) else "Invalid reply"
        code = str((resp or {}).get("errorcode", "")) if isinstance(resp, dict) else ""
        status = resp.get("status") if isinstance(resp, dict) else None
        _history_error(params, ticker, kind="api_response", status=status, code=code, message=msg,
                       data_count=0 if isinstance(resp, dict) and not resp.get("data") else None)
        _err("angel replied: " + _safe_text(msg, 100))
        if _rate_error(msg, code):
            _rate_cooldown()
            return None
        if _is_auth_error(msg, code) and not relogged:
            relogged = True
            with _candle_call_lock:
                smart = _renew_session(smart)
            if smart is None:
                return None
            continue
        if attempt >= 1 or not any(x in msg.lower() for x in ("timeout", "temporar", "busy", "try again")):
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


def _fetch_ohlcv_uncached(ticker: str, interval: str, period: str,
                normalizer: Optional[Callable[[pd.DataFrame], pd.DataFrame]] = None) -> Optional[pd.DataFrame]:
    """Return an OHLCV frame (Open/High/Low/Close/Volume, IST index) or None."""
    global _first_ok_logged
    try:
        if not is_enabled() or history_quota_wait() > 0:
            return None
        spec = _INTERVALS.get(str(interval).lower())
        days = _period_to_days(period)
        info = _token_for(ticker)
        if not (spec and days and info):
            _err(f"{ticker}: no Angel token or unsupported interval/period ({interval}/{period})")
            return None

        a_interval, max_days = spec
        _, token = info
        end = datetime.now(IST).replace(tzinfo=None)
        start = end - timedelta(days=days)

        rows: List[list] = []
        chunk_start = start
        while chunk_start < end:
            chunk_end = min(chunk_start + timedelta(days=max_days - 1), end)
            data = _candles("NSE", token, a_interval, chunk_start, chunk_end, ticker=ticker)
            if data is None:
                _err(f"no data returned for {ticker} ({interval})")
                log.warning("Angel returned no data for %s (%s); using fallback", ticker, interval)
                return None
            rows.extend(data)
            chunk_start = chunk_end + timedelta(minutes=1)

        df = _to_frame(rows) if rows else None
        if df is None:
            return None
        if not _first_ok_logged:
            _first_ok_logged = True
            log.info("Angel data OK: %s %s -> %d candles (this line prints once)", ticker, interval, len(df))
        with _lock:
            _source[str(ticker).strip().upper()] = "angel"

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


def fetch_option_reference_candles(contract, cutoff, timeframe="5m"):
    """Read-only exact NFO premium OHLCV using the verified master token.

    Production allows ONE_DAY only; intraday NFO history is blocked by
    _candles, while WebSocket ticks continue independently. No Yahoo/cash
    fallback or guessed quote; share the existing API quota and login.
    """
    import nse_calendar as nse
    try:
        now=nse.as_ist(cutoff)
        if (not is_enabled() or history_quota_wait()>0 or
            not str(contract.token).isdigit() or contract.kind not in ("CE","PE") or
            contract.expiry<now.date()):
            return None
        daily=timeframe=="1d"
        start=(now.normalize()-pd.Timedelta(days=45 if daily else 12)).replace(hour=9,minute=15)
        raw=_candles("NFO",str(contract.token),"ONE_DAY" if daily else "FIVE_MINUTE",
                     start.to_pydatetime(),now.to_pydatetime(),ticker=contract.symbol)
        if not raw:return None
        frame=_to_frame(raw)
        if frame is None:return None
        frame.index=frame.index.tz_convert(IST)
        verified = scanner_engine.completed_bars(frame,"1d" if daily else "5m",now)
        if daily:
            log.info("NFO DAILY premium %s completed_rows=%d last=%s target=%s",
                     contract.symbol, len(verified), verified.index[-1] if not verified.empty else None, now)
        return verified
    except Exception:
        log.exception("NFO reference candle lookup failed")
        return None


# ---- speed: short-lived memo so identical requests inside one scan/page cycle hit Angel once ----
_MEMO_TTL_S = 25.0
_MEMO_MAX = 120
_memo: Dict[tuple, Tuple[float, pd.DataFrame]] = {}
_memo_lock = threading.Lock()


def fetch_ohlcv(ticker: str, interval: str, period: str,
                normalizer: Optional[Callable[[pd.DataFrame], pd.DataFrame]] = None) -> Optional[pd.DataFrame]:
    """Same result as before; identical requests within a few seconds reuse the last answer."""
    if not history_enabled():
        return None
    # A candle boundary invalidates an earlier memo immediately, not 25s later.
    now_ist = pd.Timestamp.now(tz=IST)
    tf = {"1wk":"1w", "60m":"1h"}.get(str(interval).lower(), str(interval).lower())
    boundary = scanner_engine.expected_completed_end(tf, now_ist)
    key = (str(ticker).strip().upper(), str(interval).lower(), str(period).lower(),
           getattr(normalizer, "__name__", None), str(boundary))
    now = _time.monotonic()
    with _memo_lock:
        hit = _memo.get(key)
        if hit and now - hit[0] <= _MEMO_TTL_S:
            return hit[1].copy()
    df = _fetch_ohlcv_uncached(ticker, interval, period, normalizer)
    if df is not None and not df.empty:
        with _memo_lock:
            if len(_memo) >= _MEMO_MAX:
                for k in sorted(_memo, key=lambda x: _memo[x][0])[:_MEMO_MAX // 4]:
                    _memo.pop(k, None)
            _memo[key] = (now, df.copy())
    return df


def fetch_many(tickers: List[str], interval: str, period: str,
               normalizer: Optional[Callable[[pd.DataFrame], pd.DataFrame]] = None) -> Dict[str, pd.DataFrame]:
    """Angel first for every supported batch, without a universe-size cutoff.

    Stop starting new waves when the shared quota is blocked. Symbol-specific
    failures do not prevent other eligible instruments from using Angel.
    """
    out: Dict[str, pd.DataFrame] = {}
    if not history_enabled() or not is_enabled() or str(interval).lower() not in _INTERVALS or not _period_to_days(period):
        return out
    workers = max(1, min(3, int(os.environ.get("IMT_ANGEL_WORKERS", "3"))))
    def fetch(t):
        return fetch_ohlcv(t, interval, period, normalizer)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for start in range(0, len(tickers), workers):
            wait = history_quota_wait()
            if wait > 0:
                log.warning("ANGEL FIRST FALLBACK %s: quota/cooldown %.1fs; %d symbols remaining",
                            interval, wait, len(tickers)-start)
                break
            wave = tickers[start:start + workers]
            for t, df in zip(wave, pool.map(fetch, wave)):
                if df is not None and not df.empty:
                    out[t] = df
    return out


def clear_ohlcv_cache():
    with _memo_lock:
        _memo.clear()
