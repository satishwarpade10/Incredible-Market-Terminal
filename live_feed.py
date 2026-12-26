"""Live tick-by-tick prices for the Incredible Market Terminal (Angel One SmartWebSocketV2).

How it works
  * ONE background thread per server process keeps a SmartWebSocketV2 connection open and stores every
    tick in memory (latest quote + a ring buffer of recent ticks per symbol).
  * If the WebSocket cannot connect, the same thread falls back to polling Angel's ltpData
    (about 1 symbol per second) so prices still move, then retries the WebSocket.
  * The Streamlit UI never talks to Angel. It only reads memory, inside `st.fragment(run_every=...)`,
    so the table and chart refresh every second WITHOUT reloading the page.
  * The feed stops itself after 10 minutes with nobody watching and restarts when someone opens a live view.

Credentials are the same environment variables as angel_data.py. Nothing here raises into the app.
Needs: smartapi-python, pyotp, websocket-client (installed with smartapi-python), streamlit >= 1.37.

Public API
  subscribe(tickers)                 start / extend the feed (call it before reading quotes)
  get_quote(ticker) / get_quotes(..) latest quote dict: ltp, open, high, low, prev_close, volume, ts, recv
  get_ticks(ticker)                  list of (epoch_seconds, price, day_volume)
  tick_frame(ticker, minutes)        ticks as a DataFrame (IST index; Price, Volume)
  overlay_live_tick(df, interval, ticker)   candles with the forming bar updated by live ticks
  status_line(ticker=None)           one-line human readable feed status
  render_live_price_table(tickers)   self-refreshing Streamlit table
"""
from __future__ import annotations

import logging
import os
import threading
import time as _time
from collections import deque
from datetime import time as dtime
from typing import Dict, Iterable, List, Optional, Tuple
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

import angel_data
from first_candle_momentum import MONITOR
from institutional_context import parse_book
from option_momentum import PILOT, MAX_TOKENS
from nfo_ws_candles import SHADOW, enabled as shadow_enabled, MAX_CONTRACTS, MAX_SOCKET_TOKENS

log = logging.getLogger("imt.live")
if not log.handlers:
    _h = logging.StreamHandler()
    _h.setFormatter(logging.Formatter("%(asctime)s [live] %(message)s"))
    log.addHandler(_h)
    log.setLevel(logging.INFO)
    log.propagate = False

IST = ZoneInfo("Asia/Kolkata")

_PRICE_DIV = 100.0          # SmartWebSocketV2 sends prices in paise
_TICK_BUFFER = 20000        # ticks kept per symbol
_IDLE_STOP_S = 600          # stop the feed after this long with no viewer
_RESTART_GAP_S = 15         # minimum gap between feed-thread restarts
_POLL_WINDOW_S = 60         # how long to poll before retrying the WebSocket
_POLL_GAP_S = 1.1           # ltpData is limited to about 1 call per second
_STALE_AFTER_S = 20         # a quote older than this (during market hours) is flagged STALE
_RETRY_TOKEN_S = 120        # retry resolving an unknown symbol this often
_SUB_CHUNK = 50
_MODE_LTP, _MODE_QUOTE = 1, 3  # SNAP_QUOTE includes last_traded_timestamp
_NSE_CM = 1                 # exchangeType for NSE cash segment (stocks and NSE indices)


def is_market_open(now: Optional[pd.Timestamp] = None) -> bool:
    """Use the same verified cash-session calendar as completed-candle scans."""
    import nse_calendar as nse
    return nse.is_market_open(now)


def _valid_trade_ts(raw, now=None):
    """Accept actual trade timestamps only, in epoch seconds or milliseconds."""
    try:
        ts = float(raw)
        if ts > 1e12:
            ts /= 1000
        now = _time.time() if now is None else now
        if not np.isfinite(ts) or ts <= 0 or ts > now + 5:
            return None
        stamp = pd.Timestamp(ts, unit="s", tz="UTC").tz_convert(IST)
        if not is_market_open(stamp):
            return None
        return ts
    except (ValueError, TypeError, OverflowError):
        return None


class _Feed:
    def __init__(self) -> None:
        self.lock = threading.RLock()
        self.thread: Optional[threading.Thread] = None
        self.sws = None
        self.connected = False
        self.mode = "off"                      # "websocket" | "polling" | "off"
        self.stop_flag = False
        self.last_error = ""
        self.last_start = 0.0
        self.last_touch = _time.time()
        self.subs: Dict[str, Tuple[str, str]] = {}    # ticker -> (angel symbol, token)
        self.by_token: Dict[str, str] = {}            # token -> ticker
        self.nfo_tokens = set()   # separate exchange segment; never enter cash/REST maps
        self.nfo_pilot_tokens = set()
        self.nfo_shadow_tokens = set()
        self.nfo_day = None
        self.nfo_resubscribe = False
        self.viewer_symbols = set()  # scanner-only subscriptions must never add REST polling traffic
        self.unavailable: Dict[str, float] = {}       # ticker -> time we failed to resolve it
        self.quotes: Dict[str, dict] = {}
        self.ticks: Dict[str, deque] = {}

    # ------------------------------------------------------------------ public
    def touch(self) -> None:
        self.last_touch = _time.time()

    def add(self, tickers: Iterable[str], *, monitor_only: bool = False) -> None:
        self.touch()
        tickers = tuple(str(t).strip().upper() for t in tickers)
        if not monitor_only:
            with self.lock:
                self.viewer_symbols.update(t for t in tickers if t)
        wanted = []
        now = _time.time()
        for t in tickers:
            t = str(t).strip().upper()
            if not t or t in self.subs:
                continue
            if t in self.unavailable and now - self.unavailable[t] < _RETRY_TOKEN_S:
                continue
            wanted.append(t)
        resolved = {}
        for t in dict.fromkeys(wanted):                 # may download the scrip master once (cached 24h)
            try:
                resolved[t] = angel_data._token_for(t)
            except Exception as exc:
                resolved[t] = None
                self.last_error = f"token lookup failed for {t}: {exc}"[:150]
        added: List[str] = []
        with self.lock:
            for t, info in resolved.items():
                if not info or not info[1]:
                    self.unavailable[t] = now
                    continue
                self.unavailable.pop(t, None)
                self.subs[t] = (str(info[0]), str(info[1]))
                self.by_token[str(info[1])] = t
                self.ticks.setdefault(t, deque(maxlen=_TICK_BUFFER))
                added.append(t)
        if added and self.connected:
            self._send_subscribe(added)
        self.ensure_running()

    def ensure_running(self) -> None:
        with self.lock:
            if self.thread is not None and self.thread.is_alive():
                return
            if _time.time() - self.last_start < _RESTART_GAP_S:
                return
            if not angel_data.is_enabled():
                self.last_error = "Angel One environment variables are missing"
                return
            self.last_start = _time.time()
            self.stop_flag = False
            self.thread = threading.Thread(target=self._supervisor, name="imt-live-feed", daemon=True)
            self.thread.start()

    def quote(self, ticker: str) -> dict:
        with self.lock:
            return dict(self.quotes.get(str(ticker).strip().upper(), {}))

    def tick_list(self, ticker: str) -> List[tuple]:
        with self.lock:
            return list(self.ticks.get(str(ticker).strip().upper(), ()))

    # ------------------------------------------------------------ data handling
    def _apply(self, ticker: str, ltp: float, ts: Optional[float], extra: Optional[dict] = None,
               volume: Optional[int] = None, trade_ts=None) -> None:
        if not (ltp and ltp > 0 and np.isfinite(ltp)):
            return
        now = _time.time()
        ts_exchange = float(ts) if ts and np.isfinite(ts) and 0 < ts <= now + 5 else None
        ex = ts if ts and abs(now - ts) < 5 * 86400 else now      # exchange time (display only)
        # time used to place the tick in a candle: exchange time if it agrees with our clock, else local time
        eff = ex if abs(now - ex) <= 120 else now
        ts = eff
        with self.lock:
            q = self.quotes.setdefault(ticker, {})
            q["ltp"], q["ts"], q["ex_ts"], q["recv"] = float(ltp), float(eff), ts_exchange, now
            q["trade_ts"] = _valid_trade_ts(trade_ts, now)
            for k, v in (extra or {}).items():
                try:
                    if v is not None and float(v) > 0:
                        q[k] = float(v)
                except (TypeError, ValueError):
                    pass
            if volume is not None:
                q["volume"] = int(volume)
            buf = self.ticks.setdefault(ticker, deque(maxlen=_TICK_BUFFER))
            if q["trade_ts"] is not None and is_market_open() and 0 <= now - q["trade_ts"] <= _STALE_AFTER_S:
                buf.append((q["trade_ts"], float(ltp), q.get("volume")))
            return q["trade_ts"]

    def _on_data(self, wsapp, message=None) -> None:
        try:
            if message is None:
                message = wsapp
            if not isinstance(message, dict):
                return
            # NFO token IDs may collide with NSE cash IDs. Route by segment first.
            if message.get("exchange_type")==2:
                if self.connected and self.mode=="websocket":
                    PILOT.ingest(message,_time.time())
                    if shadow_enabled():
                        SHADOW.ingest(message,_time.time())
                return
            if message.get("exchange_type") not in (None, _NSE_CM):return
            token = str(message.get("token", "")).strip().strip('"')
            ticker = self.by_token.get(token)
            raw = message.get("last_traded_price")
            if ticker is None or raw is None:
                return
            ex_ts = message.get("exchange_timestamp")
            ts = float(ex_ts) / 1000.0 if ex_ts else None
            extra = {
                "open": _div(message.get("open_price_of_the_day")),
                "high": _div(message.get("high_price_of_the_day")),
                "low": _div(message.get("low_price_of_the_day")),
                "prev_close": _div(message.get("closed_price")),
            }
            trade_ts = self._apply(ticker, float(raw) / _PRICE_DIV, ts, extra, message.get("volume_trade_for_the_day"), trade_ts=message.get("last_traded_timestamp"))
            # Only valid SNAP_QUOTE exchange trade timestamps/volume are used by the new detector.
            # No polling or extra market history API calls are made for it.
            if (self.connected and self.mode == "websocket" and ticker in MONITOR.allowed
                    and message.get("subscription_mode") == _MODE_QUOTE and message.get("exchange_type") == _NSE_CM):
                try:
                    recv = _time.time()
                    book = parse_book(message, _PRICE_DIV)
                    spread = book.spread if book else None
                    depth = book.imbalance if book else None
                    MONITOR.ingest(ticker, trade_ts, float(raw)/_PRICE_DIV,
                                   message.get("volume_trade_for_the_day"),
                                   _div(message.get("average_traded_price")),
                                   extra.get("prev_close"), spread, recv, depth=depth)
                except Exception:
                    # Detector failures must not interrupt the existing feed.
                    log.debug("Momentum tick ignored", exc_info=True)
            self._check_idle()
        except Exception as exc:                      # never let a bad packet kill the socket thread
            self.last_error = f"tick parse error: {exc}"[:150]

    def _check_idle(self) -> None:
        if _time.time() - self.last_touch > _IDLE_STOP_S and not self.stop_flag:
            log.info("No viewers for %ds; stopping live feed", _IDLE_STOP_S)
            self.stop_flag = True
            try:
                if self.sws is not None:
                    self.sws.close_connection()
            except Exception:
                pass

    # ---------------------------------------------------------------- websocket
    def _send_subscribe(self, tickers: List[str]) -> None:
        sws = self.sws
        if sws is None:
            return
        eq, idx = [], []
        with self.lock:
            for t in tickers:
                sub = self.subs.get(t)
                if sub:
                    (idx if sub[1].startswith("99926") else eq).append(sub[1])
        for mode, toks in ((_MODE_QUOTE, eq), (_MODE_LTP, idx)):   # index packets only carry LTP
            for i in range(0, len(toks), _SUB_CHUNK):
                try:
                    sws.subscribe(f"imt{mode}", mode, [{"exchangeType": _NSE_CM, "tokens": toks[i:i + _SUB_CHUNK]}])
                except Exception as exc:
                    self.last_error = f"subscribe failed: {exc}"[:150]

    def subscribe_options(self, contracts, day, *, shadow=False):
        """Shared socket, separate pilot/shadow token caps. No REST polling."""
        if shadow and not shadow_enabled():return []
        with self.lock:
            sws=self.sws
            if not sws or not self.connected or self.mode!="websocket":return []
            if self.nfo_day!=day:
                if self.nfo_tokens:
                    try:
                        tokens=sorted(self.nfo_tokens)
                        for i in range(0,len(tokens),_SUB_CHUNK):
                            sws.unsubscribe("imtnfo",_MODE_QUOTE,[{"exchangeType":2,"tokens":tokens[i:i+_SUB_CHUNK]}])
                    except Exception:
                        return []
                self.nfo_tokens.clear();self.nfo_pilot_tokens.clear();self.nfo_shadow_tokens.clear()
                self.nfo_day=day;self.nfo_resubscribe=False
            if self.nfo_resubscribe and self.nfo_tokens:
                try:
                    tokens=sorted(self.nfo_tokens)
                    for i in range(0,len(tokens),_SUB_CHUNK):
                        sws.subscribe("imtnfo",_MODE_QUOTE,[{"exchangeType":2,"tokens":tokens[i:i+_SUB_CHUNK]}])
                    self.nfo_resubscribe=False
                except Exception:
                    self.last_error="NFO research resubscription unavailable"
                    return []
            active=self.nfo_shadow_tokens if shadow else self.nfo_pilot_tokens
            cap=MAX_CONTRACTS if shadow else MAX_TOKENS
            remaining=max(0,cap-len(active))
            total_room=max(0,MAX_SOCKET_TOKENS-len(self.subs)-len(self.nfo_tokens))
            # A shared token needs no second provider subscription.
            candidates=list({c.token:c for c in contracts if c.token not in active and c.expiry>day}.values())
            accepted=[]
            for c in candidates:
                if len(accepted)>=remaining:break
                if c.token in self.nfo_tokens:
                    accepted.append(c)
                elif total_room>0:
                    accepted.append(c);total_room-=1
            already=[c for c in accepted if c.token in self.nfo_tokens]
            new=[c for c in accepted if c.token not in self.nfo_tokens]
            done=list(already)
            for i in range(0,len(new),_SUB_CHUNK):
                chunk=new[i:i+_SUB_CHUNK]
                try:
                    sws.subscribe("imtnfo",_MODE_QUOTE,[{"exchangeType":2,"tokens":[c.token for c in chunk]}])
                except Exception:
                    self.last_error="NFO research subscription unavailable"
                    break
                self.nfo_tokens.update(c.token for c in chunk);done.extend(chunk)
            active.update(c.token for c in done)
            if shadow:SHADOW.register(done,day,_time.time())
            else:PILOT.register(done)
            return done

    def _run_ws_once(self) -> None:
        smart = angel_data.session()
        if smart is None:
            self.last_error = "Angel login unavailable"
            return
        try:
            from SmartApi.smartWebSocketV2 import SmartWebSocketV2
        except Exception as exc:
            self.last_error = f"SmartApi websocket import failed: {exc}"[:150]
            return
        jwt = str(getattr(smart, "access_token", "") or "").replace("Bearer ", "").strip()
        try:
            feed_token = smart.getfeedToken()
        except Exception:
            feed_token = getattr(smart, "feed_token", None)
        if not (jwt and feed_token):
            self.last_error = "Angel session has no feed token"
            return
        key, client = os.environ["ANGEL_API_KEY"], os.environ["ANGEL_CLIENT"]
        try:
            sws = SmartWebSocketV2(jwt, key, client, feed_token, max_retry_attempt=2)
        except TypeError:                              # older smartapi-python
            sws = SmartWebSocketV2(jwt, key, client, feed_token)

        def on_open(wsapp):
            MONITOR.reset()  # no continuous-candle assumptions across reconnects
            with self.lock:
                PILOT.reset_feed()
                SHADOW.disconnect(_time.time())
                self.nfo_resubscribe=bool(self.nfo_tokens)
            self.connected, self.mode = True, "websocket"
            log.info("Live WebSocket connected")
            self._send_subscribe(list(self.subs))

        def on_error(wsapp, error=None):
            self.last_error = f"websocket error: {error}"[:150]
            log.warning("Live WebSocket error: %s", error)

        def on_close(wsapp, *args):
            self.connected = False
            MONITOR.reset()
            with self.lock:
                PILOT.reset_feed();SHADOW.disconnect(_time.time())
            log.info("Live WebSocket closed")

        sws.on_open, sws.on_data, sws.on_error, sws.on_close = on_open, self._on_data, on_error, on_close
        self.sws = sws
        sws.connect()                                  # blocks until the socket closes

    def _poll_window(self, seconds: float) -> None:
        """Fallback: poll ltpData so prices keep moving while the WebSocket is down."""
        smart = angel_data.session()
        if smart is None:
            _time.sleep(min(seconds, 10))
            return
        self.mode = "polling"
        end = _time.time() + seconds
        while _time.time() < end and not self.stop_flag:
            with self.lock:
                items = [(t, info) for t, info in self.subs.items() if t in self.viewer_symbols]
            if not items:
                _time.sleep(1.0)
                continue
            for ticker, (symbol, token) in items:
                if self.stop_flag or _time.time() >= end:
                    break
                _time.sleep(_POLL_GAP_S)
                try:
                    d = (smart.ltpData("NSE", symbol, token) or {}).get("data") or {}
                    if d.get("ltp"):
                        self._apply(ticker, float(d["ltp"]), None,
                                    {"open": d.get("open"), "high": d.get("high"),
                                     "low": d.get("low"), "prev_close": d.get("close")})
                except Exception as exc:
                    self.last_error = f"ltpData failed: {exc}"[:150]
            self._check_idle()

    def _supervisor(self) -> None:
        log.info("Live feed thread started")
        while not self.stop_flag:
            try:
                self._run_ws_once()
            except Exception as exc:
                self.last_error = f"websocket crashed: {exc}"[:150]
                log.warning("Live WebSocket crashed: %s", exc)
            self.connected, self.sws = False, None
            with self.lock:
                PILOT.reset_feed();SHADOW.disconnect(_time.time())
            if self.stop_flag:
                break
            try:
                self._poll_window(_POLL_WINDOW_S)
            except Exception as exc:
                self.last_error = f"polling crashed: {exc}"[:150]
            _time.sleep(_RESTART_GAP_S)
        self.mode = "off"
        log.info("Live feed thread stopped")


def _div(v) -> Optional[float]:
    try:
        return float(v) / _PRICE_DIV if v else None
    except (TypeError, ValueError):
        return None


_feed = _Feed()


# ============================================================ public data helpers
def subscribe(tickers: Iterable[str]) -> None:
    try:
        _feed.add(tickers)
    except Exception as exc:
        _feed.last_error = f"subscribe error: {exc}"[:150]


def subscribe_momentum(tickers: Iterable[str]) -> None:
    """Extend existing WebSocket only; no additional REST polling symbols."""
    _feed.add(tickers, monitor_only=True)

def subscribe_option_research(contracts,day):
    return _feed.subscribe_options(contracts,day)

def subscribe_option_shadow(contracts,day):
    return _feed.subscribe_options(contracts,day,shadow=True)

def momentum_connected() -> bool:
    return _feed.connected and _feed.mode == "websocket"

def get_quote(ticker: str) -> dict:
    _feed.touch()
    return _feed.quote(ticker)


def get_quotes(tickers: Iterable[str]) -> Dict[str, dict]:
    _feed.touch()
    return {str(t).strip().upper(): _feed.quote(t) for t in tickers}


def get_ticks(ticker: str) -> List[tuple]:
    _feed.touch()
    return _feed.tick_list(ticker)


def tick_frame(ticker: str, minutes: Optional[int] = None) -> pd.DataFrame:
    """Recent ticks as a DataFrame (IST index; Price, Volume). minutes=None keeps everything buffered."""
    ticks = get_ticks(ticker)
    if not ticks:
        return pd.DataFrame(columns=["Price", "Volume"])
    df = pd.DataFrame(ticks, columns=["ts", "Price", "Volume"])
    if minutes:
        df = df[df["ts"] >= df["ts"].iloc[-1] - minutes * 60]
    df.index = pd.DatetimeIndex(pd.to_datetime(df.pop("ts"), unit="s", utc=True)).tz_convert(IST)
    return df


def overlay_live_tick(df: pd.DataFrame, interval: str, ticker: str) -> pd.DataFrame:
    """Return df with the forming candle updated (or created) from live ticks. Never mutates df."""
    q = get_quote(ticker)
    ltp = q.get("ltp")
    if df is None or df.empty or not ltp or not is_market_open() or _shown_ts(q) is None or not 0 <= _time.time() - _shown_ts(q) <= _STALE_AFTER_S:
        return df
    ref = float(df["Close"].iloc[-1])
    if not (0.5 * ref <= ltp <= 2.0 * ref):            # guards against a unit/scale mix-up
        return df

    out = df.copy()
    last_ts = pd.Timestamp(out.index[-1])
    last_ts = last_ts.tz_localize(IST) if last_ts.tzinfo is None else last_ts.tz_convert(IST)
    now = pd.Timestamp(_shown_ts(q), unit="s", tz="UTC").tz_convert(IST)
    ticks = _feed.tick_list(ticker)
    mins = {"1m": 1, "3m": 3, "5m": 5, "10m": 10, "15m": 15, "30m": 30, "1h": 60, "60m": 60, "4h": 240}.get(interval)

    bar_start: Optional[pd.Timestamp] = None
    if mins:
        open_t = now.normalize() + pd.Timedelta(hours=9, minutes=15)
        close_t = now.normalize() + pd.Timedelta(hours=15, minutes=30)
        n = min(max(now, open_t), close_t - pd.Timedelta(seconds=1))
        steps = int((n - open_t) // pd.Timedelta(minutes=mins))
        bar_start = open_t + pd.Timedelta(minutes=mins * steps)
    elif interval == "1d":
        bar_start = now.normalize()

    bar_end = None if bar_start is None else bar_start + (pd.Timedelta(minutes=mins) if mins else pd.Timedelta(days=1))
    in_bar = [(t, p, v) for t, p, v in ticks
              if bar_start is not None and bar_start.timestamp() <= t < bar_end.timestamp()]
    prices = [p for _, p, _ in in_bar]

    def _bar_volume() -> float:
        vols = [v for _, _, v in in_bar if v is not None]
        return float(max(vols[-1] - vols[0], 0)) if len(vols) >= 2 else 0.0

    if bar_start is None:                              # weekly / monthly: only touch the current bar
        i = out.index[-1]
        out.loc[i, "Close"] = ltp
        out.loc[i, "High"] = max(float(out.loc[i, "High"]), ltp)
        out.loc[i, "Low"] = min(float(out.loc[i, "Low"]), ltp)
        return out

    same_bar = (last_ts.normalize() == bar_start.normalize()) if interval == "1d" else (last_ts >= bar_start)
    if same_bar:
        i = out.index[-1]
        hi = max([float(out.loc[i, "High"]), ltp] + prices)
        lo = min([float(out.loc[i, "Low"]), ltp] + prices)
        out.loc[i, ["High", "Low", "Close"]] = [hi, lo, ltp]
    elif bar_start > last_ts and is_market_open(now):
        row = {"Open": prices[0] if prices else ltp, "High": max(prices + [ltp]),
               "Low": min(prices + [ltp]), "Close": ltp, "Volume": _bar_volume()}
        out.loc[bar_start] = [row.get(c, 0.0) for c in out.columns]
        out = out.sort_index()
    return out


def index_quote_status(q: dict) -> str:
    """Index LTP packets carry exchange quote time, not a stock trade time."""
    if not is_market_open():
        return "CLOSED"
    if not q or not q.get("ltp"):
        return "WAITING"
    ts = _valid_trade_ts(q.get("ex_ts"))
    if ts is None or not 0 <= _time.time() - ts <= _STALE_AFTER_S:
        return "STALE"
    return "LIVE"


def _shown_ts(q: dict) -> Optional[float]:
    """Display only the exchange timestamp, never the server receipt time."""
    return q.get("trade_ts")


def format_tick_time(q: dict) -> str:
    ts = _shown_ts(q)
    if ts is None:
        return "Trade timestamp unavailable"
    return pd.Timestamp(ts, unit="s", tz="UTC").tz_convert(IST).strftime("%d %b %Y, %H:%M:%S IST")


def status_line(ticker: Optional[str] = None, quote: Optional[dict] = None) -> str:
    st_ = _feed
    mode = {"websocket": "WebSocket (tick-by-tick)", "polling": "polling fallback (about 1 symbol/sec)",
            "off": "starting / off"}.get(st_.mode, st_.mode)
    market = "Market OPEN" if is_market_open() else "Market CLOSED"
    bits = [f"Live feed: {mode}", market]
    if ticker:
        q = st_.quote(ticker) if quote is None else quote
        if q:
            ts = _shown_ts(q)
            age = max(0, _time.time() - ts) if ts is not None else None
            bits.append(f"last tick {format_tick_time(q)}" + (f" ({age:.0f}s ago)" if age is not None else ""))
        else:
            bits.append("waiting for first tick")
    if st_.last_error and (st_.mode != "websocket" or not st_.quotes):
        bits.append(f"note: {st_.last_error}")
    return " · ".join(bits)


# ================================================================ Streamlit table
def _table_frame(tickers: List[str]) -> pd.DataFrame:
    now = _time.time()
    market_open = is_market_open()
    rows = []
    for t in tickers:
        q = _feed.quote(t)
        if t in _feed.unavailable and not q:
            feed = "NO TOKEN"
        elif not q:
            feed = "WAITING"
        elif not market_open:
            feed = "CLOSED"
        elif _shown_ts(q) is not None and now - _shown_ts(q) <= _STALE_AFTER_S:
            feed = "LIVE"
        else:
            feed = "STALE" if market_open else "CLOSED"
        ltp, pc = q.get("ltp"), q.get("prev_close")
        chg = (ltp - pc) if (ltp and pc) else np.nan
        rows.append({
            "Ticker": t,
            "LTP": ltp if ltp else np.nan,
            "Chg": chg,
            "Chg %": (chg / pc * 100.0) if (ltp and pc) else np.nan,
            "Open": q.get("open", np.nan),
            "High": q.get("high", np.nan),
            "Low": q.get("low", np.nan),
            "Prev Close": pc if pc else np.nan,
            "Volume": q.get("volume", np.nan),
            "Last Tick (IST)": (format_tick_time(q) if q else "-"),
            "Feed": feed,
        })
    return pd.DataFrame(rows)


def render_live_price_table(tickers: Iterable[str], key: str = "live_prices",
                            refresh_s: float = 1.0, max_rows: int = 60) -> None:
    """A price table that refreshes by itself every `refresh_s` seconds without a page reload."""
    import streamlit as st

    tl = list(dict.fromkeys(str(t).strip().upper() for t in tickers if str(t).strip()))[:max_rows]
    if not tl:
        return
    subscribe(tl)
    h1, h2 = st.columns([4, 1])
    h1.markdown("#### Live prices (real-time)")
    live = h2.toggle("Live", value=True, key=f"{key}_on")

    def _body() -> None:
        df = _table_frame(tl)
        cfg = {
            "LTP": st.column_config.NumberColumn(format="%.2f"),
            "Chg": st.column_config.NumberColumn(format="%+.2f"),
            "Chg %": st.column_config.NumberColumn(format="%+.2f%%"),
            "Open": st.column_config.NumberColumn(format="%.2f"),
            "High": st.column_config.NumberColumn(format="%.2f"),
            "Low": st.column_config.NumberColumn(format="%.2f"),
            "Prev Close": st.column_config.NumberColumn(format="%.2f"),
            "Volume": st.column_config.NumberColumn(format="%d"),
        }
        shown = df
        try:
            def _tone(v):
                dark = st.session_state.get("imt_dark", True)
                return ("color:#34d6a3" if dark else "color:#059669") if v > 0 else (("color:#fb7185" if dark else "color:#dc2626") if v < 0 else "")
            sty = df.style
            shown = (sty.map if hasattr(sty, "map") else sty.applymap)(_tone, subset=["Chg", "Chg %"])
        except Exception:
            shown = df
        st.dataframe(shown, hide_index=True, width="stretch", column_config=cfg)
        st.caption(f"{status_line()} · refreshed {pd.Timestamp.now(tz=IST):%H:%M:%S} IST")

    runner = st.fragment(run_every=float(refresh_s) if live else None)(_body)
    runner()
