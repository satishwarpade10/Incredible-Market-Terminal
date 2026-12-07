"""Background historical pattern matching using the original DTW and scoring rules."""
from __future__ import annotations
import hashlib, io, json, logging, threading, time
from collections import OrderedDict
from io import BytesIO
import numpy as np
import pandas as pd
import requests
from bs4 import BeautifulSoup
from numpy.lib.stride_tricks import sliding_window_view
import angel_data
import scanner_engine
from market_cache import pack
from market_data_service import scan_window_open
PATTERN_LENGTH = 60
TOP_MATCHES = 10
DTW_SHORTLIST = 30
HORIZONS = [5, 10, 20, 40, 60]
LOG = logging.getLogger('imt.history')
IST = 'Asia/Kolkata'


def get_fno_symbols():
    url = (
        "https://www.nseindia.com/static/"
        "products-services/equity-derivatives-contract-information"
    )
    headers = {
        "User-Agent": "Mozilla/5.0 Chrome/130.0 Safari/537.36",
        "Referer": "https://www.nseindia.com/",
    }
    session = requests.Session()
    session.headers.update(headers)

    response = session.get(url, timeout=30)
    response.raise_for_status()

    soup = BeautifulSoup(response.text, "html.parser")
    links = [
        a["href"]
        for a in soup.find_all("a", href=True)
        if "fo_mktlots" in a["href"].lower()
    ]
    if not links:
        raise RuntimeError("NSE F&O stock list was not found.")

    csv_url = links[0]
    if csv_url.startswith("/"):
        csv_url = "https://www.nseindia.com" + csv_url
    elif csv_url.startswith("//"):
        csv_url = "https:" + csv_url

    raw = session.get(csv_url, timeout=30)
    raw.raise_for_status()

    table = pd.read_csv(BytesIO(raw.content))
    table.columns = [str(c).strip().upper() for c in table.columns]
    symbol_col = next(c for c in table.columns if "SYMBOL" in c)

    section = table.apply(
        lambda row: row.astype(str).str.contains("Individual Securities", case=False).any(),
        axis=1,
    )
    if not section.any():
        raise RuntimeError("NSE file format changed.")

    start = section[section].index[0]
    rows = table.loc[start:].iloc[1:]
    symbols = rows[symbol_col].dropna().astype(str).str.strip()

    return sorted(
        set(s for s in symbols if s and s.upper() not in ("NAN", "SYMBOL"))
    )

def load_history(symbol, period="5y"):
    df = angel_data.fetch_ohlcv(symbol + ".NS", "1d", period)
    if df is None:
        return pd.DataFrame()
    # Angel candles are provider OHLC (no independently verified adjustment).
    if df.empty:
        return pd.DataFrame()

    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)

    required = ["Open", "High", "Low", "Close", "Volume"]
    if not all(c in df.columns for c in required):
        return pd.DataFrame()

    df = df[required].copy()
    df = df.apply(pd.to_numeric, errors="coerce")
    df = df.dropna()
    df = df[~df.index.duplicated(keep="last")]
    df = df.sort_index()
    return df

def clean_index(df):
    out = df.copy()
    out.index = pd.to_datetime(out.index)
    if out.index.tz is not None:
        out.index = out.index.tz_convert(IST).tz_localize(None)
    return out.sort_index()

def make_timeframes(df):
    df = clean_index(df)
    aggregation = {
        "Open": "first",
        "High": "max",
        "Low": "min",
        "Close": "last",
        "Volume": "sum",
    }
    return {
        "1D": df,
        "1W": df.resample("W-FRI").agg(aggregation).dropna(),
        "1M": df.resample("ME").agg(aggregation).dropna(),
    }

def get_reference_pattern(df, timeframe, end_date=None, session_day=None):
    df = clean_index(df)
    session = pd.Timestamp(session_day or _today()).normalize()
    if timeframe == "1D":
        cutoff = session
    elif timeframe == "1W":
        cutoff = session - pd.Timedelta(days=(session.weekday() - 4) % 7)
    elif timeframe == "1M":
        month_end = session + pd.offsets.MonthEnd(0)
        last_weekday = month_end - pd.Timedelta(days=max(month_end.weekday() - 4, 0))
        cutoff = month_end if session >= last_weekday else session.replace(day=1) - pd.Timedelta(days=1)
    else:
        raise ValueError("Unsupported timeframe.")
    if end_date is not None:
        cutoff = min(cutoff, pd.Timestamp(end_date).normalize())
    df = df[df.index.normalize() <= cutoff]

    if len(df) < PATTERN_LENGTH:
        raise ValueError("Not enough completed candles for this timeframe.")

    return df.tail(PATTERN_LENGTH).copy()

def dtw_distance(a, b, window=8):
    n = len(a)
    m = len(b)
    w = max(window, abs(n - m))

    matrix = np.full((n + 1, m + 1), np.inf)
    matrix[0, 0] = 0

    for i in range(1, n + 1):
        for j in range(max(1, i - w), min(m, i + w) + 1):
            cost = abs(a[i - 1] - b[j - 1])
            matrix[i, j] = cost + min(
                matrix[i - 1, j],
                matrix[i, j - 1],
                matrix[i - 1, j - 1],
            )

    return matrix[n, m] / (n + m)

def scan_timeframe(timeframe, reference, all_data, reference_pattern):
    target = reference_pattern[["Open", "High", "Low", "Close"]].to_numpy(dtype=float)
    if len(target) != PATTERN_LENGTH:
        raise ValueError("Invalid reference pattern.")
    if target[0, 3] <= 0:
        raise ValueError("Invalid reference price.")

    target_norm = target / target[0, 3] - 1
    target_close = target_norm[:, 3]
    target_start = reference_pattern.index[0]

    candidates = []
    total_windows = 0

    for symbol, frames in all_data.items():
        df = clean_index(frames[timeframe])
        if len(df) < PATTERN_LENGTH:
            continue

        values = df[["Open", "High", "Low", "Close"]].to_numpy(dtype=float)
        if not np.isfinite(values).all():
            continue

        windows = sliding_window_view(values, window_shape=PATTERN_LENGTH, axis=0).transpose(0, 2, 1)
        starts = np.arange(len(windows))
        ends = starts + PATTERN_LENGTH - 1

        eligible = np.asarray(df.index[PATTERN_LENGTH - 1 :] < target_start)
        windows = windows[eligible]
        starts = starts[eligible]
        ends = ends[eligible]

        if len(windows) == 0:
            continue

        total_windows += len(windows)
        base = windows[:, :1, 3:4]
        valid = base[:, 0, 0] != 0
        normalized = (windows / np.where(base == 0, np.nan, base)) - 1
        valid &= np.isfinite(normalized).all(axis=(1, 2))

        if not valid.any():
            continue

        normalized = normalized[valid]
        starts = starts[valid]
        ends = ends[valid]

        target_z = (target_close - target_close.mean()) / (target_close.std() + 1e-9)
        window_close = normalized[:, :, 3]
        window_z = (window_close - window_close.mean(axis=1, keepdims=True)) / (
            window_close.std(axis=1, keepdims=True) + 1e-9
        )

        structure_error = np.mean(np.abs(window_z - target_z[None, :]), axis=1)
        candle_error = np.mean(np.abs(normalized - target_norm[None, :, :]), axis=(1, 2))

        fast_score = 0.40 * structure_error + 0.30 * candle_error
        shortlist = np.argsort(fast_score)[:DTW_SHORTLIST]

        for ix in shortlist:
            candidates.append(
                {
                    "Stock": symbol,
                    "Start_Index": int(starts[ix]),
                    "End_Index": int(ends[ix]),
                    "Structure_Error": float(structure_error[ix]),
                    "Candle_Error": float(candle_error[ix]),
                }
            )

    if not candidates:
        return pd.DataFrame(), total_windows

    candidates = sorted(
        candidates,
        key=lambda x: 0.40 * x["Structure_Error"] + 0.30 * x["Candle_Error"],
    )[:DTW_SHORTLIST]

    results = []
    for item in candidates:
        symbol = item["Stock"]
        df = clean_index(all_data[symbol][timeframe])
        start = item["Start_Index"]
        end = item["End_Index"]

        historical = df.iloc[start : end + 1]
        hist_values = historical[["Open", "High", "Low", "Close"]].to_numpy(dtype=float)
        hist_norm = (hist_values / hist_values[0, 3]) - 1
        dtw_error = dtw_distance(target_close, hist_norm[:, 3])

        score = 0.40 * item["Structure_Error"] + 0.30 * item["Candle_Error"] + 0.30 * dtw_error
        entry = float(historical["Close"].iloc[-1])

        row = {
            "Stock": symbol,
            "Pattern_Start": str(historical.index[0].date()),
            "Pattern_End": str(historical.index[-1].date()),
            "Similarity_Score": round(score, 6),
            "Structure_Error": round(item["Structure_Error"], 6),
            "Candle_Error": round(item["Candle_Error"], 6),
            "DTW_Error": round(dtw_error, 6),
            "_Start_Index": start,
            "_End_Index": end,
        }

        for horizon in HORIZONS:
            future_index = end + horizon
            if future_index < len(df) and entry > 0:
                future_close = float(df["Close"].iloc[future_index])
                row[f"After_{horizon}"] = round((future_close / entry - 1) * 100, 2)
            else:
                row[f"After_{horizon}"] = np.nan

        results.append(row)

    result = (
        pd.DataFrame(results)
        .sort_values("Similarity_Score", ascending=True)
        .head(TOP_MATCHES)
        .reset_index(drop=True)
    )
    return result, total_windows


def _key(*parts):
    return hashlib.sha256(json.dumps(['historical-v1', *parts], separators=(',', ':')).encode()).hexdigest()


def _today(now=None):
    """Latest normal NSE weekday session with closing-price publication grace."""
    now = pd.Timestamp.now(tz=IST) if now is None else pd.Timestamp(now)
    now = now.tz_localize(IST) if now.tzinfo is None else now.tz_convert(IST)
    if pd.Timestamp('15:30').time() <= now.time() < pd.Timestamp('15:45').time():
        now = now.normalize() + pd.Timedelta(hours=15, minutes=29)
    return scanner_engine.expected_completed_end('1d', now).date().isoformat()


def _chart_pack(frame):
    return frame.to_json(orient='split', date_format='iso', double_precision=15)


def chart_unpack(payload):
    frame = pd.read_json(io.StringIO(payload), orient='split', convert_dates=False)
    frame.index = pd.to_datetime(frame.index)
    return frame


class HistoryService:
    """One bounded worker, shared across all users; browser only reads results.

    Prefer Angel history; use Yahoo OHLC only as a disclosed fallback.
    History is refreshed per completed trading session, stored locally one symbol at a time.
    The existing Angel request throttle is shared with the candle scheduler.
    """
    def __init__(self, fin, store):
        self.store = store
        self.fin = fin
        self.angel_streak = 0
        self.angel_retry_at = 0.0
        self.manual_retry_at = {}
        self.fallback = tuple(sorted({t.removesuffix('.NS') for t in fin.DEFAULT_FNO_TICKERS}))
        self._symbols = self.fallback
        self.live_nse = False
        self.lock = threading.RLock()
        self.wake = threading.Event()
        self.stop = threading.Event()
        self.custom = OrderedDict()
        self.urgent = OrderedDict()  # explicit user searches, not default warmups
        self.attempts = {}
        self.restored = set()
        self.day = ''
        self.history = {}
        self.thread = None
        self.history_ready = False
        self.retry_after = 0
        self.retry_done = False
        self.repair_after = 0.0
        self.repair_day = ""
        self.revision = 0
        self.window_state = None
        self._progress = {"stage": "idle", "day": "", "checked": 0, "total": 0, "usable": 0, "symbol": "", "job": None}
        # Reuse the latest universe across process restarts when storage survives.
        saved = self.store.get(_key('universe-v2'))
        if saved is not None and 'symbol' in saved[2]:
            universe = tuple(str(v) for v in saved[2]['symbol'] if str(v))
            if universe:
                self._symbols = universe
                self.live_nse = bool(saved[2].attrs.get('live_nse'))

    def start(self):
        self.thread = threading.Thread(target=self.loop, name='imt-historical-worker', daemon=True)
        self.thread.start()

    def symbols(self):
        with self.lock:
            return self._symbols, self.live_nse

    def job(self, symbols, reference, timeframe, end_date=None):
        return (tuple(symbols), str(reference), str(timeframe), str(end_date) if end_date else None)

    def key(self, job):
        return _key('result-session-v2', *job)

    def _canonical_job(self, job):
        # Browser can submit its old universe while the worker refreshes NSE's list.
        # Keep the chosen reference/timeframe/date and use the current displayed list.
        with self.lock:
            if job[1] in self._symbols:
                return (self._symbols, *job[1:])
        return job

    def request(self, job, priority=False):
        job = self._canonical_job(job)
        # Do not reserve a preparation slot for an already saved selection.
        hit = self.store.meta(self.key(job)) if priority else None
        with self.lock:
            self.custom.pop(job, None)
            self.custom[job] = None
            repair_due = bool(hit and hit[0] == _today() and hit[2].get('missing') and time.monotonic() >= self.repair_after)
            if priority and (repair_due or not (hit and hit[0] == _today() and not hit[2].get('error'))):
                self.urgent.pop(job, None)
                self.urgent[job] = None
                key = self.key(job)
                # Explicit retry bypasses the automatic ten-minute backoff, bounded to once per 30s.
                if hit and (hit[2].get('error') or repair_due) and time.monotonic() >= self.manual_retry_at.get(key, 0):
                    self.attempts.pop(key, None)
                    self.manual_retry_at[key] = time.monotonic() + 30
                LOG.warning('AUTO HISTORY REQUEST %s %s', job[1], job[2])
            while len(self.custom) > 12:
                old, _ = self.custom.popitem(last=False)
                self.urgent.pop(old, None)
        self.wake.set()

    def has_urgent_work(self):
        with self.lock:
            return bool(self.urgent)

    def _allowed(self):
        # Outside automatic hours, only a click on Find Historical Matches
        # can enable work, never a widget rerun or default prewarm.
        return not self.stop.is_set() and (scan_window_open() or self.has_urgent_work())

    def _job_allowed(self, job):
        with self.lock:
            return not self.stop.is_set() and (scan_window_open() or job in self.urgent)

    def _finish_urgent(self, job):
        with self.lock:
            self.urgent.pop(job, None)

    def _ordered_jobs(self, symbols):
        default = 'SBICARD' if 'SBICARD' in symbols else symbols[0]
        with self.lock:
            urgent = list(reversed(self.urgent))
            requested = list(reversed(self.custom))
        if not scan_window_open():
            return urgent
        return list(dict.fromkeys(urgent + requested +
                    [self.job(symbols, default, tf) for tf in ('1D', '1W', '1M')]))

    def read(self, job):
        job = self._canonical_job(job)
        hit = self.store.get(self.key(job))
        target = _today()
        paused = not self._job_allowed(job)
        if hit is None:
            return {'state':'pending', 'frame':None, 'boundary':'', 'saved':0, 'target':target,'paused':paused}
        boundary, saved, frame = hit
        if frame.attrs.get('error'):
            with self.lock:
                queued = job in self.urgent
            state = 'pending' if queued else 'failed'
        else:
            with self.lock:
                repairing = job in self.urgent and bool(frame.attrs.get('missing'))
            state = ('updating' if repairing else ('partial' if frame.attrs.get('missing') else 'ready')) if boundary == target else 'updating'
        return {'state':state, 'frame':frame, 'boundary':boundary, 'saved':saved, 'target':target,'paused':paused}

    def _set_progress(self, stage, **fields):
        with self.lock:
            self._progress = {"stage": stage, "day": "", "checked": 0,
                              "total": 0, "usable": 0, "symbol": "", "job": None, **fields}

    def progress(self, job, target=None):
        """Read-only snapshot for UI polling; never requests provider data."""
        job = self._canonical_job(job)
        target = target or _today()
        with self.lock:
            progress = dict(self._progress)
            queued = job in self.urgent or job in self.custom
            urgent = job in self.urgent
        if not self._job_allowed(job):
            return {"stage": "paused"}
        if progress['day'] == target:
            if progress['stage'] in ('universe', 'history'):
                return progress
            if progress['job'] == job and progress['stage'] in ('waiting', 'matching'):
                return progress
        if progress['stage'] == 'matching' or progress['stage'] == 'waiting':
            return {"stage": "queued", "reason": "Another historical search is in progress."}
        if self.thread is not None and not self.thread.is_alive():
            return {"stage": "offline"}
        if self.attempts.get(self.key(job), 0) > time.monotonic() and not urgent:
            return {"stage": "retry", "reason": "Last attempt has ended. Select Find Historical Matches to request another search."}
        return {"stage": "queued" if queued else "idle"}

    @staticmethod
    def _daily_frame(frame, cutoff):
        if frame is None or frame.empty:
            return None
        required = ['Open', 'High', 'Low', 'Close', 'Volume']
        if not all(c in frame.columns for c in required):
            return None
        frame = frame[required].copy()
        frame.index = pd.to_datetime(frame.index, errors='coerce')
        frame = frame.loc[~frame.index.isna()]
        frame = clean_index(frame).apply(pd.to_numeric, errors='coerce').dropna()
        frame.index = frame.index.normalize()
        frame = frame[~frame.index.duplicated(keep='last')]
        frame = frame[(frame.index <= cutoff) & (frame.index >= cutoff - pd.Timedelta(days=5*366))]
        valid = (frame[['Open','High','Low','Close']] > 0).all(axis=1)
        valid &= frame['High'] >= frame[['Open','Low','Close']].max(axis=1)
        valid &= frame['Low'] <= frame[['Open','High','Close']].min(axis=1)
        return frame[valid]

    @staticmethod
    def _fresh(frame, cutoff):
        return frame is not None and len(frame) >= 100 and frame.index[-1] == cutoff

    def _provider_history(self, symbol, period, provider):
        if provider == 'angel':
            return load_history(symbol, period)
        ticker = symbol + '.NS'
        return self.fin.fetch_batch_ohlcv([ticker], '1d', period, _prefer_angel=False).get(ticker)

    def _history_for(self, symbol, day):
        key = _key('ohlcv-session-v2', symbol)
        cached = self.store.get(key)
        if cached is None:
            cached = self.store.get(_key('ohlcv', symbol))
        cutoff = pd.Timestamp(day)
        prior = None
        prior_source = 'angel'
        if cached is not None and not cached[2].empty:
            prior_source = cached[2].attrs.get('history_provider', 'angel')
            prior = self._daily_frame(cached[2], cutoff)
            if self._fresh(prior, cutoff):
                prior.attrs['history_provider'] = prior_source
                if cached[0] != day or self.store.meta(key) is None:
                    stored = prior.copy()
                    stored.index = stored.index.strftime('%Y-%m-%dT%H:%M:%S')
                    self.store._put(key, day, time.time(), pack(stored))
                return prior
        incremental = prior is not None and len(prior) >= 100 and 0 < (cutoff - prior.index[-1]).days <= 10
        # Keep the same provider for incremental updates; never splice two sources.
        providers = ['angel', 'yahoo'] if prior_source != 'yahoo' else ['yahoo', 'angel']
        with scanner_engine.SCAN_LOCK:
            if not self._allowed() or _today() != day:
                return None
            for provider in providers:
                if provider == 'angel' and time.monotonic() < self.angel_retry_at:
                    continue
                use_incremental = incremental and provider == prior_source
                try:
                    raw = self._provider_history(symbol, '20d' if use_incremental else '5y', provider)
                    raw_count = len(raw) if raw is not None else 0
                    raw_last = raw.index.max() if raw_count else None
                    frame = self._daily_frame(raw, cutoff)
                    if use_incremental and frame is not None and not frame.empty:
                        # A split or historical restatement can alter the overlap; rebuild instead of splicing.
                        overlap = prior.index.intersection(frame.index)
                        if len(overlap) and np.allclose(prior.loc[overlap,'Close'], frame.loc[overlap,'Close'], rtol=0.005, atol=0.01):
                            frame = pd.concat([prior, frame]).sort_index()
                            frame = frame[~frame.index.duplicated(keep='last')]
                        else:
                            frame = self._daily_frame(self._provider_history(symbol, '5y', provider), cutoff)
                except Exception as exc:
                    LOG.warning('AUTO HISTORY SOURCE FAILED %s %s: %s', symbol, provider, type(exc).__name__)
                    frame = None
                    raw_count, raw_last = 0, None
                if not self._fresh(frame, cutoff):
                    if provider == 'angel':
                        self.angel_streak += 1
                        if self.angel_streak >= 5:
                            self.angel_retry_at = time.monotonic() + 120
                            self.angel_streak = 0
                    LOG.warning('AUTO HISTORY UNUSABLE %s %s raw_rows=%d raw_last=%s valid_rows=%d valid_last=%s expected=%s', symbol, provider, raw_count, raw_last,
                             len(frame) if frame is not None else 0,
                             frame.index[-1] if frame is not None and len(frame) else None, day)
                    continue
                if provider == 'angel':
                    self.angel_streak = 0
                frame.attrs['history_provider'] = provider
                stored = frame.copy()
                stored.index = stored.index.strftime('%Y-%m-%dT%H:%M:%S')
                self.store._put(key, day, time.time(), pack(stored))
                if provider == 'yahoo':
                    LOG.info('AUTO HISTORY FALLBACK %s Yahoo OHLC rows=%d', symbol, len(frame))
                return frame
        return None

    def _repair_missing(self, symbols, day):
        """Bounded explicit-date Yahoo recovery; never replace a verified history.

        A successful network response is not sufficient: the same OHLC and
        completed-session checks still apply. No cross-provider concatenation.
        """
        if self.repair_day == day and time.monotonic() < self.repair_after:
            return 0
        missing = [symbol for symbol in symbols if symbol not in self.history]
        if not missing or not self._allowed() or _today() != day:
            return 0
        self.repair_day = day
        self.repair_after = time.monotonic() + 600
        cutoff = pd.Timestamp(day)
        start = (cutoff - pd.DateOffset(years=5)).date().isoformat()
        end = (cutoff + pd.Timedelta(days=1)).date().isoformat()
        recovered = 0
        LOG.warning('AUTO HISTORY RECOVERY START missing=%d start=%s end_exclusive=%s', len(missing), start, end)
        for offset in range(0, len(missing), 12):
            if not self._allowed() or _today() != day:
                break
            batch = missing[offset:offset+12]
            tickers = [symbol + '.NS' for symbol in batch]
            self._set_progress('history', day=day, checked=offset, total=len(missing),
                               usable=len(self.history), symbol=batch[0])
            try:
                with scanner_engine.SCAN_LOCK, scanner_engine.YAHOO_LOCK:
                    if not self._allowed() or _today() != day:
                        break
                    raw = self.fin.yf.download(tickers=' '.join(tickers), start=start, end=end,
                        interval='1d', group_by='ticker', threads=3, auto_adjust=False,
                        ignore_tz=True, progress=False, timeout=12)
                for symbol, ticker in zip(batch, tickers):
                    try:
                        original = self.fin._extract_ticker_slice(raw, ticker, len(batch))
                        normalized = self.fin._normalize_single_ohlcv(original)
                        frame = self._daily_frame(normalized, cutoff)
                        if not self._fresh(frame, cutoff):
                            LOG.warning('AUTO HISTORY RECOVERY UNUSABLE %s raw_rows=%d valid_rows=%d last=%s expected=%s',
                                symbol, len(original), len(frame) if frame is not None else 0,
                                frame.index[-1] if frame is not None and len(frame) else None, day)
                            continue
                        frame.attrs['history_provider'] = 'yahoo'
                        stored = frame.copy()
                        stored.index = stored.index.strftime('%Y-%m-%dT%H:%M:%S')
                        self.store._put(_key('ohlcv-session-v2', symbol), day, time.time(), pack(stored))
                        self.history[symbol] = frame
                        recovered += 1
                    except Exception as exc:
                        LOG.warning('AUTO HISTORY RECOVERY FAILED %s: %s', symbol, type(exc).__name__)
            except Exception as exc:
                LOG.warning('AUTO HISTORY RECOVERY BATCH FAILED %s: %s', batch[0], type(exc).__name__)
            self._set_progress('history', day=day, checked=min(offset+len(batch),len(missing)),
                               total=len(missing), usable=len(self.history), symbol=batch[-1])
            self.stop.wait(.2)
        self.repair_after = time.monotonic() + 600
        if recovered:
            self.revision += 1
            self.attempts.clear()
        LOG.warning('AUTO HISTORY RECOVERY DONE recovered=%d usable=%d/%d', recovered, sum(s in self.history for s in symbols), len(symbols))
        return recovered

    def _prepare(self, day):
        if not self._allowed():
            return False
        self._set_progress('universe', day=day)
        try:
            symbols = tuple(get_fno_symbols())
            if not symbols:
                raise ValueError('empty list')
            live = True
        except Exception:
            symbols, live = self.symbols()
        if not self._allowed() or _today() != day:
            return False
        # Canonicalize queued selections atomically if NSE refreshed its list.
        with self.lock:
            self._symbols, self.live_nse = symbols, live
            self.custom = OrderedDict((self._canonical_job(j), None) for j in self.custom)
            self.urgent = OrderedDict((self._canonical_job(j), None) for j in self.urgent)
            self.history_ready = False
            extras = [symbol for j in self.urgent for symbol in j[0] if symbol not in symbols]
        universe = pd.DataFrame({'symbol': list(symbols)})
        universe.attrs['live_nse'] = live
        self.store._put(_key('universe-v2'), day, time.time(), pack(universe))
        self.history = {}
        self.retry_done = False
        self.retry_after = time.monotonic() + 600
        self.revision = 0
        LOG.warning('AUTO HISTORY PREPARE %d stocks day=%s', len(symbols), day)
        # Reference stock first; one provider call chain at a time, never a
        # multi-symbol burst. Existing Angel request throttle still applies.
        preferred = ['SBICARD'] if 'SBICARD' in symbols else [symbols[0]]
        with self.lock:
            selected = [job[1] for job in reversed(self.urgent) if job[1] in symbols]
        ordered = list(dict.fromkeys(selected + preferred + list(symbols) + extras))
        for count, symbol in enumerate(ordered, 1):
            if not self._allowed() or _today() != day:
                return False
            self._set_progress('history', day=day, checked=count-1, total=len(ordered),
                               usable=len(self.history), symbol=symbol)
            try:
                frame = self._history_for(symbol, day)
                if frame is not None:
                    self.history[symbol] = frame
            except Exception as exc:
                LOG.warning('History %s unavailable: %s', symbol, type(exc).__name__)
            self._set_progress('history', day=day, checked=count, total=len(ordered),
                               usable=len(self.history))
            if count == 1 or count % 10 == 0 or count == len(ordered):
                LOG.warning('AUTO HISTORY PROGRESS %d/%d checked; %d usable',
                            count, len(ordered), len(self.history))
            self.stop.wait(.1)
        self._repair_missing(symbols, day)
        if not self._allowed() or _today() != day:
            return False
        with self.lock:
            self.history_ready = True
        self.retry_after = time.monotonic() + 600
        LOG.warning('AUTO HISTORY DATA READY %d/%d stocks', len(self.history), len(symbols))
        return True

    def _compute(self, job, day):
        symbols, reference, tf, end = job
        if reference not in self.history:
            # A new manual request can recover its reference without downloading the entire universe.
            self._set_progress('history', day=day, checked=0, total=1, usable=0, symbol=reference)
            recovered = self._history_for(reference, day)
            if recovered is not None:
                self.history[reference] = recovered
                self.revision += 1
            self._set_progress('matching', day=day, job=job)
        missing = [s for s in symbols if s not in self.history]
        result = pd.DataFrame()
        attrs = {'missing':missing, 'universe_size':len(symbols), 'total_windows':0,
                 'reference_chart':'', 'charts':[], 'error':'', 'history_revision':self.revision,
                 'reference_provider': self.history[reference].attrs.get('history_provider','angel') if reference in self.history else '',
                 'yahoo_history_count': sum(self.history[s].attrs.get('history_provider') == 'yahoo' for s in symbols if s in self.history)}
        try:
            if reference not in self.history:
                raise ValueError(f'No verified historical data for {reference} from the available providers for {day}. Click Find Historical Matches to retry this stock.')
            # Same timeframe aggregation and matching algorithm as original app.
            data = {s:{tf:make_timeframes(self.history[s])[tf]} for s in symbols if s in self.history}
            ref = get_reference_pattern(data[reference][tf], tf, end, session_day=day)
            attrs['reference_chart'] = _chart_pack(ref)
            result, total = scan_timeframe(tf, reference, data, ref)
            attrs['total_windows'] = int(total)
            for _, row in result.head(3).iterrows():
                df = clean_index(data[row['Stock']][tf])
                start, finish = int(row['_Start_Index']), int(row['_End_Index'])
                attrs['charts'].append(_chart_pack(df.iloc[start:min(len(df),finish+61)]))
        except ValueError as exc:
            attrs['error'] = str(exc)
        if _today() != day:
            return
        result.attrs.update(attrs)
        self.store.put(self.key(job), day, result)
        if attrs['error']:
            LOG.warning('AUTO HISTORY FAILED %s %s: %s', reference, tf, attrs['error'])
        else:
            LOG.warning('AUTO HISTORY READY %s %s rows=%d missing=%d/%d', reference, tf, len(result), len(missing), len(symbols))

    def loop(self):
        # Wait for the web service startup/first scanner work.
        if self.stop.wait(5):
            return
        while not self.stop.is_set():
            try:
                self.wake.clear()
                allowed = scan_window_open()
                if self.window_state != allowed:
                    LOG.warning('AUTO HISTORY automatic warmup %s; manual requests allowed 24x7', 'ACTIVE' if allowed else 'PAUSED')
                    self.window_state = allowed
                if not self._allowed():
                    self.wake.wait(15)
                    continue
                day = _today()
                if not allowed:
                    with self.lock:
                        pending = list(self.urgent)
                    for job in pending:
                        key = self.key(job)
                        if key not in self.restored:
                            self.store.restore(key)
                            self.restored.add(key)
                        hit = self.store.meta(key)
                        if hit and hit[0] == day and not hit[2].get('error') and not hit[2].get('missing'):
                            self._finish_urgent(job)
                    if not self.has_urgent_work():
                        self.wake.wait(15)
                        continue
                if self.day != day or not self.history_ready:
                    self.attempts.clear()
                    self.restored.clear()
                    try:
                        prepared = self._prepare(day)
                    finally:
                        self._set_progress('idle')
                    if not prepared:
                        continue
                    self.day = day
                symbols, _ = self.symbols()
                # Explicit requests can recover missing histories after hours too.
                if self.has_urgent_work() and time.monotonic() >= self.repair_after:
                    try:
                        self._repair_missing(symbols, day)
                    finally:
                        self._set_progress('idle')
                # Serve requested patterns before retrying missing universe data.
                if scan_window_open() and not self.has_urgent_work() and not self.retry_done and time.monotonic() >= self.retry_after:
                    self.retry_done = True
                    recovered = 0
                    for symbol in symbols:
                        if symbol in self.history:
                            continue
                        if self.stop.is_set() or not scan_window_open() or _today() != day:
                            break
                        try:
                            frame = self._history_for(symbol, day)
                            if frame is not None:
                                self.history[symbol] = frame
                                recovered += 1
                        except Exception:
                            pass
                        self.stop.wait(.1)
                    if recovered:
                        self.revision += 1
                        self.attempts.clear()
                ran = False
                for job in self._ordered_jobs(symbols):
                    if not self._job_allowed(job):
                        continue
                    key = self.key(job)
                    if key not in self.restored:
                        self.store.restore(key)
                        self.restored.add(key)
                    hit = self.store.meta(key)
                    if hit and hit[0] == day and not hit[2].get('error') and (not hit[2].get('missing') or set(hit[2]['missing']) == {s for s in job[0] if s not in self.history}):
                        self._finish_urgent(job)
                        continue
                    if self.attempts.get(key, 0) > time.monotonic():
                        self._finish_urgent(job)
                        continue
                    self.attempts[key] = time.monotonic() + 600
                    self._set_progress('waiting', day=day, job=job)
                    try:
                        with scanner_engine.SCAN_LOCK:
                            if not self._job_allowed(job):
                                self.attempts.pop(key, None)
                                continue
                            self._set_progress('matching', day=day, job=job)
                            LOG.warning('AUTO HISTORY START %s %s', job[1], job[2])
                            try:
                                self._compute(job, day)
                            finally:
                                self._finish_urgent(job)
                    finally:
                        self._set_progress('idle')
                    ran = True
                    break
                if not ran:
                    self.wake.wait(5)
                else:
                    self.stop.wait(.2)
            except Exception:
                LOG.exception('Historical worker failed; will retry')
                self.stop.wait(10)


_HISTORY = None


def start_history_service(fin, store):
    global _HISTORY
    if _HISTORY is None:
        _HISTORY = HistoryService(fin, store)
        _HISTORY.start()
    return _HISTORY


def get_history_service():
    return _HISTORY
