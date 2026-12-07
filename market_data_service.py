"""One server-side candle scheduler, shared by all Streamlit sessions.
No Streamlit session state or authenticated user information in jobs.
Only one heavy job at a time, using existing provider locks and rate limits.
"""
from __future__ import annotations
from dataclasses import dataclass
import hashlib
import json
import logging
import threading
import time
import os
import pandas as pd
import scanner_engine
from market_cache import ResultStore, SCHEMA

LOG = logging.getLogger('imt.autoscan')
IST = 'Asia/Kolkata'
def scan_window_open(now=None):
    """Normal weekday scan window, 09:00 inclusive, 16:00 exclusive, IST."""
    now = pd.Timestamp.now(tz=IST) if now is None else pd.Timestamp(now)
    now = now.tz_localize(IST) if now.tzinfo is None else now.tz_convert(IST)
    return now.weekday() < 5 and 9 * 60 <= now.hour * 60 + now.minute < 16 * 60


TF_ORDER = ('15m', '5m', '30m', '10m', '1h', '4h', '1d', '1w', '1mo')

@dataclass(frozen=True)
class Job:
    tickers: tuple
    interval: str
    params: tuple
    clock_tf: str

    @classmethod
    def make(cls, tickers, interval, **kwargs):
        clock = '5m' if kwargs.get('legacy_snapshot') else interval
        return cls(tuple(tickers), interval, tuple(sorted(kwargs.items())), clock)

    @property
    def key(self):
        identity = [SCHEMA, self.tickers, self.interval, self.params, self.clock_tf]
        if dict(self.params).get('source_tag') in {'paid_index_setups', 'paid_fno_intraday', 'paid_fno_positional'}:
            identity.append('display-only-session-daily-close-v4')
        raw = json.dumps(identity, separators=(',', ':'))
        return hashlib.sha256(raw.encode()).hexdigest()

    @property
    def label(self):
        return f"{dict(self.params).get('source_tag', 'scan')} {self.interval}"

    def boundary(self, now):
        return scanner_engine.expected_completed_end(self.clock_tf, now)


def fno_jobs(fin, tf, count, lookback, mode):
    return (
        Job.make(fin.INDEX_TICKERS, '1d', period='1y', lookback_days=lookback, source_tag='paid_index_snapshot', legacy_snapshot=True),
        Job.make(fin.INDEX_TICKERS, tf, period=fin.PAID_FNO_PERIODS[tf], lookback_days=lookback, source_tag='paid_index_setups', momentum_lookback_bars=lookback),
        Job.make(fin.DEFAULT_FNO_TICKERS[:count], tf, period=fin.PAID_FNO_PERIODS[tf], lookback_days=lookback, source_tag=f'paid_fno_{mode.lower()}', momentum_lookback_bars=lookback),
    )


def daily_job(tickers, tf, latest_only=True, include_fallback=True):
    return Job.make(tickers, tf, source_tag='daily_live', latest_only=bool(latest_only),
                    include_fallback=bool(include_fallback))



def swing_job(fin, lookback=20, min_return=2.0, above_sma50=True):
    """Exact original swing selection, evaluated on completed daily candles."""
    return Job.make(fin.SWING_CANDIDATE_TICKERS, '1d', period='1y',
                    lookback_days=int(lookback), min_return_pct=float(min_return),
                    above_sma50=bool(above_sma50), source_tag='paid_swing_scanner')


def investment_job(fin, lookback=30, above_sma200=True):
    """Exact original investment selection, evaluated on completed daily candles."""
    return Job.make(fin.INVESTMENT_CANDIDATE_TICKERS, '1d', period='1y',
                    lookback_days=int(lookback), above_sma200=bool(above_sma200),
                    source_tag='paid_investment_scanner')

def standard_jobs(fin):
    jobs = {}
    # Every available timeframe, both modes, default 10-bar lookback and full universe.
    # Group compatible requests by timeframe; default-priority mode first.
    for tf in TF_ORDER:
        modes = ('Intraday', 'Positional') if tf in ('5m','10m','15m','30m') else ('Positional', 'Intraday')
        for mode in modes:
            for job in fno_jobs(fin, tf, len(fin.DEFAULT_FNO_TICKERS), 10, mode):
                jobs.setdefault(job.key, job)
    # Default 60 and full universe, all five Daily Live timeframes.
    for tf in ('5m', '30m', '1d', '1w', '1mo'):
        for count in dict.fromkeys((min(60, len(fin.DEFAULT_FNO_TICKERS)), len(fin.DEFAULT_FNO_TICKERS))):
            job = daily_job(fin.DEFAULT_FNO_TICKERS[:count], tf)
            jobs.setdefault(job.key, job)
    # The original UI defaults, prepared even when nobody opens these modules.
    for job in (swing_job(fin), investment_job(fin)):
        jobs.setdefault(job.key, job)
    return jobs


class Scheduler:
    def __init__(self, fin, store=None, now=None):
        self.fin = fin
        self.store = store or ResultStore()
        self.now = now or (lambda: pd.Timestamp.now(tz=IST))
        self.defaults = standard_jobs(fin)
        self.custom = {}  # bounded recent custom settings; default jobs never evicted
        self.custom_limit = max(3, min(24, int(os.environ.get('IMT_SCAN_CUSTOM_JOBS', '9'))))
        self.priority = set()
        self.restore_requested = set()
        self.manual = {}  # explicit requests only; never populated by page reads
        self.manual_running = None
        self.manual_failed = {}  # key -> (boundary, monotonic retry deadline, reason)
        self.last_attempt = {}  # id -> (boundary, monotonic deadline, attempts)
        self.restored = set()
        self.lock = threading.RLock()
        self.wake = threading.Event()
        self.stop = threading.Event()
        self.thread = None
        self.active = None
        self.cursor = 0
        self.priority_streak = 0
        self.history_service = None
        self.history_priority_deadline = None
        self.window_state = None

    def start(self):
        with self.lock:
            if self.thread and self.thread.is_alive():
                return
            self.thread = threading.Thread(target=self.loop, name='imt-candle-scheduler', daemon=True)
            self.thread.start()

    def request(self, jobs, *, priority=False, manual=False):
        # Never fetch market data or acquire SCAN_LOCK from a browser action.
        with self.lock:
            for job in jobs:
                k = job.key
                if k not in self.defaults:
                    self.custom.pop(k, None)
                    self.custom[k] = job
                if k not in self.restored:
                    self.restore_requested.add(k)
                if priority or manual:
                    self.priority.add(k)
                if manual:
                    target = str(job.boundary(self.now()))
                    hit = self.store.meta(k)
                    failure = self.manual_failed.get(k)
                    # Same-session prepared results are reusable, including partial results.
                    # A second click or a second customer must not queue duplicate work.
                    if (not hit or hit[0] != target) and k != self.manual_running:
                        if not failure or failure[0] != target or time.monotonic() >= failure[1]:
                            if k in self.manual or len(self.manual) < self.custom_limit:
                                self.manual.setdefault(k, job)
                                self.manual_failed.pop(k, None)
                            else:
                                self.manual_failed[k] = (target, time.monotonic() + 90, "Manual queue is full — retry after 90 seconds")
            while len(self.custom) > self.custom_limit:
                old = next((key for key in self.custom if key not in self.manual and key != self.manual_running), None)
                if old is None:
                    break
                self.custom.pop(old)
                self.priority.discard(old)
                self.last_attempt.pop(old, None)
                self.restored.discard(old)
                self.restore_requested.discard(old)
                self.manual.pop(old, None)
                self.manual_failed.pop(old, None)
        self.wake.set()

    def read(self, job):
        # Latest saved result, never a synchronous scan. The boundary is reported
        # separately from the actual per-symbol SignalCandleTimeIST values.
        hit = self.store.get(job.key)
        now = self.now()
        paused = not scan_window_open(now)
        target = job.boundary(now)
        target_key = str(target) if target is not None else ''
        with self.lock:
            failure = self.manual_failed.get(job.key)
            manual_state = ('running' if self.manual_running == job.key else
                            'queued' if job.key in self.manual else
                            'failed' if failure and failure[0] == target_key else '')
            restoring = job.key in self.restore_requested and job.key not in self.restored
        if hit is None:
            return {'state':'pending','target':target_key,'frame':None,'boundary':'','saved':0,'paused':paused,
                    'manual_state':manual_state,'restoring':restoring,
                    'manual_error': failure[2] if manual_state == 'failed' else ''}
        boundary, saved, frame = hit
        full = bool(frame.attrs.get('imt_full_fresh_universe', False))
        state = ('ready' if full else 'partial') if boundary == target_key else 'updating'
        # Snapshot uses a 5-minute scheduling clock but preserves legacy daily
        # metrics (possibly forming); its rows retain actual data timestamps.
        return {'state':state,'target':target_key,'frame':frame,'boundary':boundary,'saved':saved,'paused':paused,
                'manual_state':manual_state,'restoring':restoring,
                    'manual_error': failure[2] if manual_state == 'failed' else ''}

    def _due(self, job, now, mono):
        if not scan_window_open(now):
            return False
        boundary = job.boundary(now)
        if boundary is None or now < boundary:
            return False
        # These daily-only modules use completed session data. Give providers
        # time to publish the closing price before freezing the day's result.
        if dict(job.params).get('source_tag') in {'paid_swing_scanner', 'paid_investment_scanner'}:
            if now < boundary.normalize() + pd.Timedelta(hours=15, minutes=45):
                return False
        key = str(boundary)
        hit = self.store.meta(job.key)
        if hit and hit[0] == key:
            # Valid complete results remain available throughout the candle.
            # Partial results are retried at most twice per five minutes, without
            # discarding valid results or hammering a missing ticker.
            pending_close = hit[2].get('imt_display_candle_move', {}).get('final_close_pending', False)
            if pending_close and now < boundary.normalize() + pd.Timedelta(hours=15, minutes=45):
                return False  # final close not yet expected from provider
            if hit[2].get('imt_full_fresh_universe', False) and not pending_close:
                return False
            if time.time() - hit[1] < 150:
                return False
        attempt = self.last_attempt.get(job.key)
        if attempt and attempt[0] == key and mono < attempt[1]:
            return False
        # Allow late final-session data to arrive, but cap closed-market retries.
        if now.weekday() >= 5 or now.time() >= pd.Timestamp('15:30').time() or now.time() < pd.Timestamp('09:15').time():
            if attempt and attempt[0] == key and attempt[2] >= 3:
                pending_close = bool(hit and hit[0] == key and hit[2].get('imt_display_candle_move', {}).get('final_close_pending', False))
                # Permit a bounded late-publication retry window, without
                # keeping a missing provider request running all night.
                if not pending_close or attempt[2] >= 6 or now >= boundary.normalize() + pd.Timedelta(hours=18):
                    return False
        return True

    def _yield_to_history(self, now, mono):
        # During market hours the completed-candle jobs retain their original
        # priority. After hours, give an explicit historical search a bounded
        # 45-second uninterrupted preparation window, then allow a live job.
        active = (now.weekday() < 5 and
                  pd.Timestamp('09:15').time() <= now.time() < pd.Timestamp('15:30').time())
        urgent = self.history_service is not None and self.history_service.has_urgent_work()
        if active or not urgent:
            self.history_priority_deadline = None
            return False
        if self.history_priority_deadline is None:
            self.history_priority_deadline = mono + 45
            LOG.warning('AUTO HISTORY PRIORITY: yielding closed-market scheduler to requested search')
        return mono < self.history_priority_deadline

    def step(self):
        now = self.now()
        allowed = scan_window_open(now)
        if self.window_state != allowed:
            LOG.warning('AUTO SCAN %s: weekday window 09:00–16:00 IST', 'ACTIVE' if allowed else 'PAUSED')
            self.window_state = allowed
        if not allowed:
            # Reading saved results is permitted at all hours. Restore only requested
            # keys and never download market candles for ordinary page visits.
            with self.lock:
                restore_key = next(iter(self.restore_requested), None)
            if restore_key is not None:
                self.store.restore(restore_key)
                with self.lock:
                    self.restored.add(restore_key)
                    self.restore_requested.discard(restore_key)
                return True
            return self._step_manual()
        # A click near 16:00 must not disappear when the window closes.
        # Normal candle jobs retain their scheduling rules; explicit requests
        # are consumed after the matching job has been attempted.
        with self.lock:
            self.priority.update(self.manual)
        mono = time.monotonic()
        if self._yield_to_history(now, mono):
            return False
        with self.lock:
            jobs = list(self.defaults.values()) + list(self.custom.values())
            if not jobs:
                return False
            start = self.cursor % len(jobs)
            ordered = jobs[start:] + jobs[:start]
            requested = set(self.priority)
        # Honor requests without permanently starving the default schedule.
        preferred = [j for j in ordered if j.key in requested] if self.priority_streak < 3 else []
        rest = [j for j in ordered if j not in preferred]
        # Recently closed candles take precedence over startup/backfill jobs.
        # Within a boundary, prioritize 15m, then 5m/30m and other timeframes.
        def freshness(job):
            b = job.boundary(now)
            recent = b is not None and 0 <= (now-b).total_seconds() <= 120
            # Never let same-boundary retries crowd out first-time preparation.
            previous = self.last_attempt.get(job.key)
            retry = previous is not None and previous[0] == str(b)
            return (0 if recent else 1, int(retry), TF_ORDER.index(job.interval) if recent else 0)
        rest.sort(key=freshness)
        for job in preferred + rest:
            if job.key not in self.restored:
                self.store.restore(job.key)
                with self.lock:
                    self.restored.add(job.key)
                    self.restore_requested.discard(job.key)
            if not self._due(job, now, mono):
                with self.lock:
                    self.priority.discard(job.key)
                    hit = self.store.meta(job.key)
                    if hit and hit[0] == str(job.boundary(now)):
                        self.manual.pop(job.key, None)
                continue
            with self.lock:
                self.active = job.label
                explicit = job.key in self.manual
                if explicit:
                    self.manual_running = job.key
                self.priority.discard(job.key)
                self.cursor = (jobs.index(job)+1) % len(jobs)
                self.priority_streak = self.priority_streak+1 if job.key in requested else 0
                self.history_priority_deadline = None
            try:
                self.run_job(job)
            except Exception:
                LOG.exception('Automatic scanner job failed: %s', job.label)
            finally:
                with self.lock:
                    self.active = None
                    if explicit:
                        self.manual_running = None
                        # If the window closed before the scan could start,
                        # preserve the request for the after-hours path.
                        if scan_window_open(self.now()):
                            self.manual.pop(job.key, None)
            return True
        return False

    def _step_manual(self):
        """One explicitly requested, missing result; no automatic night retries."""
        with self.lock:
            if not self.manual:
                return False
            k = next(iter(self.manual))
            job = self.manual.pop(k)
            self.manual_running = k
            self.active = job.label
            self.priority.discard(k)
        target = str(job.boundary(self.now()))
        try:
            hit = self.store.meta(k)
            if not hit or hit[0] != target:
                LOG.warning('MANUAL SCAN START %s candle=%s', job.label, target)
                self.run_job(job, manual=True)
            hit = self.store.meta(k)
            if not hit or hit[0] != target:
                with self.lock:
                    self.manual_failed[k] = (target, time.monotonic() + 90, "No verified completed candle available from providers — retry after 90 seconds")
                LOG.warning('MANUAL SCAN unavailable %s candle=%s', job.label, target)
            else:
                LOG.warning('MANUAL SCAN READY %s candle=%s', job.label, target)
        except Exception:
            with self.lock:
                self.manual_failed[k] = (target, time.monotonic() + 90, "Manual scan failed — see Render logs; retry after 90 seconds")
            LOG.exception('Manual scan failed: %s', job.label)
        finally:
            with self.lock:
                self.manual_running = None
                self.active = None
        return True

    def run_job(self, job, *, manual=False):
        # All existing provider requests remain inside the same process and share
        # Angel's throttle, Yahoo's lock and the existing scanner lock.
        with scanner_engine.SCAN_LOCK:
            now = self.now()
            if not scan_window_open(now) and not manual:
                return
            boundary = job.boundary(now)
            if boundary is None:
                return
            key = str(boundary)
            prev = self.last_attempt.get(job.key)
            attempts = prev[2]+1 if prev and prev[0] == key else 1
            active = now.weekday() < 5 and pd.Timestamp('09:15').time() <= now.time() < pd.Timestamp('15:30').time()
            if not manual:
                self.last_attempt[job.key] = (key, time.monotonic()+(90 if active else 600), attempts)
            if not manual:
                LOG.warning('AUTO SCAN START %s candle=%s', job.label, key)
            params = dict(job.params)
            if params.get('source_tag') == 'daily_live':
                frame = self.fin.run_scheduled_daily_scan(job.interval, job.tickers,
                    params['latest_only'], params['include_fallback'], now)
            else:
                frame = self.fin._scan_custom_universe_core(job.tickers, interval=job.interval,
                            candle_key=key, _precompute=True, _scheduled_cutoff=now, **params)
            if str(job.boundary(self.now())) != key:
                LOG.warning('AUTO SCAN superseded %s candle=%s; newest boundary will be queued', job.label, key)
                return
            total = int(frame.attrs.get('imt_universe_size',0))
            missing = list(frame.attrs.get('imt_missing_or_stale', []))
            if not total or len(missing) >= total:
                LOG.warning('%s SCAN no verified coverage %s expected=%s total=%d missing=%d; keeping last result', 'MANUAL' if manual else 'AUTO', job.label, key, total, len(missing))
                return
            # Do not downgrade a same-boundary result when a retry has worse coverage.
            old = self.store.get(job.key)
            if old and old[0] == key and len(old[2].attrs.get('imt_missing_or_stale', [])) < len(missing):
                return
            frame.attrs['imt_scheduler_boundary'] = key
            self.store.put(job.key, key, frame)
            LOG.warning('%s SCAN %s %s candle=%s rows=%d missing=%d/%d', 'MANUAL' if manual else 'AUTO', 'SAVED' if manual else 'READY', job.label, key, len(frame), len(missing), total)

    def loop(self):
        LOG.warning('Automatic candle scheduler started: %d standard jobs; no browser session needed', len(self.defaults))
        # Let the web server start first; do not delay its health check.
        if self.stop.wait(3):
            return
        while not self.stop.is_set():
            try:
                self.wake.clear()
                if not self.step():
                    self.wake.wait(2)
                else:
                    self.stop.wait(.15)
            except Exception:
                LOG.exception('Automatic scheduler loop failed; retrying')
                self.stop.wait(5)

_SERVICE = None

def start_service(fin):
    global _SERVICE
    if _SERVICE is None:
        _SERVICE = Scheduler(fin)
        _SERVICE.start()
        from historical_service import start_history_service
        _SERVICE.history_service = start_history_service(fin, _SERVICE.store)
    return _SERVICE


def get_service():
    return _SERVICE
