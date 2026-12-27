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
import nse_calendar as nse
from market_cache import ResultStore, SCHEMA

LOG = logging.getLogger('imt.autoscan')
IST = 'Asia/Kolkata'
def scan_window_open(now=None):
    """Compatibility API: candle scheduler is available 24x7.

    Actual scan eligibility is still controlled by completed candle boundaries,
    verified result storage, publication grace periods, and retry limits.
    HistoricalService also imports this API.
    """
    return True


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
        import nse_calendar as nse
        identity = [SCHEMA, nse.CACHE_VERSION, self.tickers, self.interval, self.params, self.clock_tf]
        if dict(self.params).get('source_tag') == 'daily_live' and self.interval == '1d':
            identity.append('daily-session-close-v6')
        if dict(self.params).get('source_tag') in {'paid_index_setups', 'paid_fno_intraday', 'paid_fno_positional'}:
            identity.append('verified-signal-and-daily-close-v5')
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


def market_rank_job(tickers, tf):
    """Shared factual completed-candle rankings, one job per selected universe/timeframe."""
    return Job.make(tuple(dict.fromkeys(tickers)), tf, source_tag='market_rank_v1')


def strict_premium_cash_job(tickers, tf):
    return Job.make(tuple(dict.fromkeys(tickers)), tf, source_tag="strict_premium_cash_v3")


def daily_job(tickers, tf, latest_only=True, include_fallback=True):
    return Job.make(tickers, tf, source_tag='daily_live', latest_only=bool(latest_only),
                    include_fallback=bool(include_fallback))



def swing_job(fin, lookback=20, min_return=2.0, above_sma50=True):
    """Exact original swing selection, evaluated on completed daily candles."""
    return Job.make(fin.SWING_CANDIDATE_TICKERS, '1d', period='1y',
                    lookback_days=int(lookback), min_return_pct=float(min_return),
                    above_sma50=bool(above_sma50), source_tag='paid_swing_scanner')


def investment_job(fin, lookback=30, above_sma200=True, *, timeframe="1d"):
    """Selected completed candle timeframe; daily 200-DMA filter stays daily."""
    if timeframe not in {"1d","1w","1mo"}: raise ValueError("Invalid investment timeframe")
    return Job.make(fin.INVESTMENT_CANDIDATE_TICKERS, timeframe,
                    period={"1d":"1y","1w":"3y","1mo":"5y"}[timeframe],
                    lookback_days=int(lookback), above_sma200=bool(above_sma200),
                    source_tag='paid_investment_scanner')

def standard_jobs(fin):
    jobs = {}
    # Warm the daily factual rank for both customer modules even if no page is open.
    # Other factual timeframes stay shared/on-demand, avoiding duplicated heavy jobs.
    for tickers in (fin.DEFAULT_FNO_TICKERS, fin.INVESTMENT_CANDIDATE_TICKERS):
        job = market_rank_job(tickers, '1d')
        jobs.setdefault(job.key, job)
    # Daily anchors and the audited intraday horizons run without any UI open.
    for tf in ("1d","5m","30m","1h"):
        job=strict_premium_cash_job(fin.DEFAULT_FNO_TICKERS,tf)
        jobs.setdefault(job.key,job)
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
    for job in (swing_job(fin), *(investment_job(fin,timeframe=tf) for tf in ("1d","1w","1mo"))):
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
        self.last_attempt = {}  # id -> (boundary, monotonic deadline, attempts)
        self.restored = set()
        self.lock = threading.RLock()
        self.wake = threading.Event()
        self.stop = threading.Event()
        self.thread = None
        self.active = None
        self.active_key = None
        self.daily_outcomes = {}  # (boundary, outcome) for truthful daily status
        self.cursor = 0
        self.priority_streak = 0
        self.default_dispatches = 0  # periodically serve the round-robin order
        self.fair_cursor = 0  # independent of recent-candle and user priority picks
        self.history_service = None
        self.history_priority_deadline = None

    def start(self):
        with self.lock:
            if self.thread and self.thread.is_alive():
                return
            self.thread = threading.Thread(target=self.loop, name='imt-candle-scheduler', daemon=True)
            self.thread.start()

    def request(self, jobs, *, priority=False):
        """Register selections for automatic candle-based background preparation."""
        with self.lock:
            for job in jobs:
                k = job.key
                if k not in self.defaults:
                    self.custom.pop(k, None)
                    self.custom[k] = job
                if k not in self.restored:
                    self.restore_requested.add(k)
                if priority:
                    self.priority.add(k)
            while len(self.custom) > self.custom_limit:
                old = next(iter(self.custom))
                self.custom.pop(old)
                self.priority.discard(old)
                self.last_attempt.pop(old, None)
                self.daily_outcomes.pop(old, None)
                self.restored.discard(old)
                self.restore_requested.discard(old)
        self.wake.set()

    @staticmethod
    def _is_daily_close(job):
        return dict(job.params).get('source_tag') == 'daily_live' and job.interval == '1d'

    @staticmethod
    def _tracks_outcome(job):
        return Scheduler._is_daily_close(job) or dict(job.params).get('source_tag') in {'market_rank_v1','strict_premium_cash_v3'}

    @staticmethod
    def _daily_close_wait(job, now, boundary):
        return (dict(job.params).get('source_tag') in {'daily_live','strict_premium_cash_v3'} and job.interval == '1d'
                and boundary is not None and now < boundary + nse.PUBLICATION_DELAY)

    def read(self, job):
        hit = self.store.get(job.key)
        now = nse.as_ist(self.now())
        paused = False
        target = job.boundary(now)
        target_key = str(target) if target is not None else ''
        with self.lock:
            restoring = job.key in self.restore_requested and job.key not in self.restored
            active = self.active_key == job.key
            outcome = self.daily_outcomes.get(job.key)
            attempt = self.last_attempt.get(job.key)
        phase = 'running' if active else ('restoring' if restoring else 'queued')
        if not active and not restoring and outcome and outcome[0] == target_key:
            if attempt and attempt[0] == target_key and time.monotonic() < attempt[1]:
                phase = outcome[1]
        if hit is None:
            return {'state':'pending','target':target_key,'frame':None,'boundary':'','saved':0,'paused':paused,
                    'restoring':restoring,'phase':phase}
        boundary, saved, frame = hit
        full = bool(frame.attrs.get('imt_full_fresh_universe', False))
        state = ('ready' if full else 'partial') if boundary == target_key else 'updating'
        return {'state':state,'target':target_key,'frame':frame,'boundary':boundary,'saved':saved,'paused':paused,
                'restoring':restoring,'phase':phase}

    def _due(self, job, now, mono):
        boundary = job.boundary(now)
        if boundary is None or now < boundary:
            return False
        if dict(job.params).get('source_tag') == 'strict_premium_cash_v3' and job.interval != '1d':
            # Fresh in-session candidate; after close allow last-session review,
            # never label an old candle as a live signal.
            if nse.is_market_open(now):
                if boundary.date()!=now.date() or (now-boundary).total_seconds()>150:return False
            elif now<boundary+nse.PUBLICATION_DELAY:
                return False
        # These daily-only modules use completed session data. Give providers
        # time to publish the closing price before freezing the day's result.
        if dict(job.params).get('source_tag') in {'paid_swing_scanner', 'paid_investment_scanner'}:
            if now < boundary + nse.PUBLICATION_DELAY:
                return False
        if self._daily_close_wait(job, now, boundary):
            return False
        key = str(boundary)
        hit = self.store.meta(job.key)
        if hit and hit[0] == key:
            # Valid complete results remain available throughout the candle.
            # Partial results are retried at most twice per five minutes, without
            # discarding valid results or hammering a missing ticker.
            pending_close = hit[2].get('imt_display_candle_move', {}).get('final_close_pending', False)
            if pending_close and now < boundary + nse.PUBLICATION_DELAY:
                return False  # final close not yet expected from provider
            if hit[2].get('imt_full_fresh_universe', False) and not pending_close:
                return False
            if time.time() - hit[1] < 150:
                return False
        attempt = self.last_attempt.get(job.key)
        if attempt and attempt[0] == key and mono < attempt[1]:
            return False
        # No permanent after-hours cutoff. Failed/partial jobs remain eligible
        # after their retry deadline, even overnight. Full results still skip.
        return True

    def _yield_to_history(self, now, mono):
        # During market hours the completed-candle jobs retain their original
        # priority. After hours, give an explicit historical search a bounded
        # 45-second uninterrupted preparation window, then allow a live job.
        active = nse.is_market_open(now)
        urgent = self.history_service is not None and self.history_service.has_urgent_work()
        if active or not urgent:
            self.history_priority_deadline = None
            return False
        if self.history_priority_deadline is None:
            self.history_priority_deadline = mono + 45
            LOG.warning('AUTO HISTORY PRIORITY: yielding closed-market scheduler to requested search')
        return mono < self.history_priority_deadline

    def step(self):
        now = nse.as_ist(self.now())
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
            previous = self.last_attempt.get(job.key)
            retry = previous is not None and previous[0] == str(b)
            # Bootstrap the full daily universe once per session if no result
            # has been saved. Smaller Daily selections reuse its histories.
            bootstrap = (self._is_daily_close(job) and
                         len(job.tickers) == len(self.fin.DEFAULT_FNO_TICKERS) and
                         not retry and self.store.meta(job.key) is None)
            return (-2 if recent and job.interval=="5m" and dict(job.params).get("source_tag")=="strict_premium_cash_v3" else (-1 if bootstrap else (0 if recent else 1)), int(retry), TF_ORDER.index(job.interval) if recent else 0)
        # A continuous stream of 5m/10m/15m boundaries must not starve
        # the slower timeframes. Every fourth non-priority dispatch takes
        # the existing round-robin order, while still respecting _due().
        if self.default_dispatches % 4 != 3:
            rest.sort(key=freshness)
        else:
            # Independent cursor: recent-candle picks cannot reset the
            # position in the default sweep and starve a slower timeframe.
            default_keys = list(self.defaults)
            offsets = {k: (i-self.fair_cursor) % len(default_keys)
                       for i, k in enumerate(default_keys)} if default_keys else {}
            rest.sort(key=lambda j: offsets.get(j.key, len(default_keys)))
        for job in preferred + rest:
            if job.key not in self.restored:
                self.store.restore(job.key)
                with self.lock:
                    self.restored.add(job.key)
                    self.restore_requested.discard(job.key)
            if not self._due(job, now, mono):
                # A selected daily scan awaiting recovery must not lose its
                # priority just because the provider is in a retry cooldown.
                with self.lock:
                    hit = self.store.meta(job.key) if self._is_daily_close(job) else None
                    complete = (hit and hit[0] == str(job.boundary(now)) and
                                hit[2].get('imt_full_fresh_universe', False))
                    if not self._is_daily_close(job) or complete:
                        self.priority.discard(job.key)
                continue
            with self.lock:
                self.active = job.label
                self.active_key = job.key
                if not self._is_daily_close(job):
                    self.priority.discard(job.key)
                self.cursor = (jobs.index(job)+1) % len(jobs)
                if job in preferred:
                    self.priority_streak += 1
                else:
                    self.priority_streak = 0
                    if self.default_dispatches % 4 == 3 and job.key in self.defaults:
                        self.fair_cursor = (list(self.defaults).index(job.key)+1) % len(self.defaults)
                    self.default_dispatches += 1
                self.history_priority_deadline = None
            try:
                self.run_job(job)
            except Exception:
                if self._tracks_outcome(job):
                    self.daily_outcomes[job.key] = (str(job.boundary(now)), 'error')
                LOG.exception('Automatic scanner job failed: %s', job.label)
            finally:
                with self.lock:
                    self.active = None
                    self.active_key = None
            return True
        return False

    def run_job(self, job):
        import nse_calendar as nse
        # All existing provider requests remain inside the same process and share
        # Angel's throttle, Yahoo's lock and the existing scanner lock.
        with scanner_engine.SCAN_LOCK:
            now = nse.as_ist(self.now())
            boundary = job.boundary(now)
            if boundary is None or self._daily_close_wait(job, now, boundary):
                return
            # Recheck eligibility after obtaining the shared provider lock.
            if not self._due(job, now, time.monotonic()):
                return
            key = str(boundary)
            prev = self.last_attempt.get(job.key)
            attempts = prev[2]+1 if prev and prev[0] == key else 1
            active = nse.is_market_open(now)
            # Bounded retry frequency, not a permanent three-attempt stop.
            # Closed-session failures back off to 30 minutes; complete cached
            # jobs never run again for the same boundary.
            delay = 90 if active else min(1800, 300 * (2 ** min(attempts - 1, 3)))
            self.last_attempt[job.key] = (key, time.monotonic()+delay, attempts)
            LOG.warning('AUTO SCAN START %s candle=%s', job.label, key)
            params = dict(job.params)
            if params.get('source_tag') == 'market_rank_v1':
                frame = self.fin.run_scheduled_market_rank(job.tickers, job.interval, now)
            elif params.get('source_tag') == 'strict_premium_cash_v3':
                frame = self.fin.run_scheduled_strict_premium_cash(job.tickers,job.interval,now)
            elif params.get('source_tag') == 'daily_live':
                frame = self.fin.run_scheduled_daily_scan(job.interval, job.tickers,
                    params['latest_only'], params['include_fallback'], now)
            else:
                frame = self.fin._scan_custom_universe_core(job.tickers, interval=job.interval,
                            candle_key=key, _precompute=True, _scheduled_cutoff=now, **params)
            newest = job.boundary(self.now())
            if str(newest) != key:
                # These detectors explicitly validate and truncate their data
                # at the captured cutoff. Keep a verified earlier intraday
                # result when processing crosses a candle boundary, instead
                # of leaving the page empty indefinitely. Never relabel it.
                # The legacy snapshot has different (live) input semantics.
                safe = (newest is not None and newest > boundary and
                        newest.date() == boundary.date() and job.interval in scanner_engine.INTRADAY_TFS and
                        params.get('source_tag') in {'daily_live', 'paid_index_setups',
                            'paid_fno_intraday', 'paid_fno_positional', 'market_rank_v1','strict_premium_cash_v3'})
                if not safe:
                    LOG.warning('AUTO SCAN superseded %s candle=%s; newest boundary will be queued', job.label, key)
                    return
                LOG.warning('AUTO SCAN completed earlier candle %s candle=%s; saving verified result while newest is pending', job.label, key)
            total = int(frame.attrs.get('imt_universe_size',0))
            missing = list(frame.attrs.get('imt_missing_or_stale', []))
            if not total or len(missing) >= total:
                if self._tracks_outcome(job):
                    self.daily_outcomes[job.key] = (key, 'unavailable')
                    self.last_attempt[job.key] = (key, time.monotonic()+delay, attempts)
                LOG.warning('AUTO SCAN no verified coverage %s expected=%s total=%d missing=%d; keeping last result', job.label, key, total, len(missing))
                return
            # Do not downgrade a same-boundary result when a retry has worse coverage.
            old = self.store.get(job.key)
            if old and (old[0] > key or (old[0] == key and
                       len(old[2].attrs.get('imt_missing_or_stale', [])) < len(missing))):
                return
            frame.attrs['imt_scheduler_boundary'] = key
            self.store.put(job.key, key, frame)
            if self._tracks_outcome(job):
                self.daily_outcomes.pop(job.key, None)
            if self._is_daily_close(job):
                if not missing:
                    with self.lock:
                        self.priority.discard(job.key)
            LOG.warning('AUTO SCAN READY %s candle=%s rows=%d missing=%d/%d', job.label, key, len(frame), len(missing), total)

    def loop(self):
        LOG.warning('Automatic candle scheduler started: %d standard jobs; available 24x7; no browser session needed', len(self.defaults))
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
        # Independent, lightweight, shared WebSocket monitor; no blocking heavy job or per-viewer scan.
        try:
            from first_candle_momentum import MONITOR
            import live_feed
            MONITOR.start(fin.DEFAULT_FNO_TICKERS, live_feed, fin.SECTOR_BY_SYMBOL)
        except Exception:
            LOG.exception('First candle monitor unavailable; existing candle scheduler continues')
        try:
            from option_momentum import PILOT, build_catalog
            import angel_data
            import requests
            def load_option_catalog(allowed,day):
                # Separate bounded stream; once per day on success, back-off on failure.
                # Public instrument list only, no paid history/quotes or login.
                with requests.get(angel_data.SCRIP_MASTER_URL,timeout=(5,25),stream=True) as response:
                    response.raise_for_status()
                    return build_catalog(angel_data._iter_master_items(response.iter_content(chunk_size=65536)),allowed,day)
            PILOT.start(live_feed,MONITOR,load_option_catalog)
            from premium_candle_rank import PREMIUM_CANDLES
            def read_strict_cash(tf):
                hit=_SERVICE.store.get(strict_premium_cash_job(fin.DEFAULT_FNO_TICKERS,tf).key)
                return hit[2] if hit else None
            PREMIUM_CANDLES.start(PILOT,load_option_catalog,tuple(fin.DEFAULT_FNO_TICKERS),read_strict_cash,
                                   angel_data.fetch_option_reference_candles,scanner_engine.SCAN_LOCK)
        except Exception:
            LOG.exception('Private option research unavailable; cash scanner continues')
        from historical_service import start_history_service
        _SERVICE.history_service = start_history_service(fin, _SERVICE.store)
    return _SERVICE


def get_service():
    return _SERVICE
