import contextlib
import io
import html
import logging
import re
import time
import time as time_module
import threading
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import datetime, time
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional, Tuple
from urllib.parse import quote_plus
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import json
import requests
import streamlit as st
from streamlit.errors import StreamlitAPIException
import streamlit.components.v1 as components
import yfinance as yf
import os
import angel_data
import live_feed
import scanner_engine
import nse_calendar as nse
from precision_engine import enrich_candidates, backtest_signal_rules, walk_forward_holdout, clear_snapshot_cache, SECTOR_BY_SYMBOL
from PIL import Image as PILImage

# Incredible Market Terminal branding (Render / Streamlit page title and favicon)
APP_DIR = Path(__file__).resolve().parent
IMT_LOGO_PATH = APP_DIR / "logo.png"
try:
    _imt_page_icon = PILImage.open(IMT_LOGO_PATH) if IMT_LOGO_PATH.exists() else "📈"
except Exception:
    _imt_page_icon = "📈"

# app.py configures the page itself. This module is also imported at server startup.
from streamlit.runtime.scriptrunner import get_script_run_ctx
if get_script_run_ctx(suppress_warning=True) is not None:
    st.set_page_config(
        page_title="IncredMT | Stock Market Analytics", page_icon=_imt_page_icon,
        layout="wide", initial_sidebar_state="expanded",
    )
PAYMENT_API_BASE_URL = "https://imt-payment-api.onrender.com"
# Enable analytics software subscriptions; set False to pause new sales if needed.
NEW_ANALYTICS_SUBSCRIPTIONS_ENABLED = True
IST = ZoneInfo("Asia/Kolkata")

DEFAULT_FNO_TICKERS: List[str] = [
    "RELIANCE.NS", "TCS.NS", "HDFCBANK.NS", "ICICIBANK.NS", "INFY.NS",
    "HINDUNILVR.NS", "ITC.NS", "SBIN.NS", "BHARTIARTL.NS", "KOTAKBANK.NS",
    "LT.NS", "AXISBANK.NS", "ASIANPAINT.NS", "MARUTI.NS", "SUNPHARMA.NS",
    "TITAN.NS", "ULTRACEMCO.NS", "BAJFINANCE.NS", "WIPRO.NS", "HCLTECH.NS",
    "ONGC.NS", "NTPC.NS", "POWERGRID.NS", "M&M.NS", "JSWSTEEL.NS",
    "TATASTEEL.NS", "ADANIENT.NS", "ADANIPORTS.NS", "COALINDIA.NS", "BPCL.NS",
    "GRASIM.NS", "TECHM.NS", "HINDALCO.NS", "CIPLA.NS", "DRREDDY.NS",
    "EICHERMOT.NS", "DIVISLAB.NS", "APOLLOHOSP.NS", "SBILIFE.NS", "HDFCLIFE.NS",
    "BAJAJFINSV.NS", "HEROMOTOCO.NS", "BRITANNIA.NS", "INDUSINDBK.NS", "LTM.NS",
    "ICICIPRULI.NS", "TRENT.NS", "SWIGGY.NS", "BEL.NS", "HAL.NS", "IOC.NS",
    "GAIL.NS", "BANKBARODA.NS", "PNB.NS", "CANBK.NS", "FEDERALBNK.NS",
    "IDFCFIRSTB.NS", "AUBANK.NS", "CHOLAFIN.NS", "SHRIRAMFIN.NS", "MUTHOOTFIN.NS",
    "RECLTD.NS", "PFC.NS", "IRCTC.NS", "TVSMOTOR.NS", "ASHOKLEY.NS",
    "BOSCHLTD.NS", "MOTHERSON.NS", "BHARATFORG.NS", "BALKRISIND.NS", "MRF.NS",
    "ETERNAL.NS", "JIOFIN.NS", "DLF.NS", "GODREJPROP.NS", "OBEROIRLTY.NS",
    "PRESTIGE.NS", "PHOENIXLTD.NS", "HAVELLS.NS", "VOLTAS.NS", "CROMPTON.NS",
    "POLYCAB.NS", "PIIND.NS", "UPL.NS", "SRF.NS", "ASTRAL.NS",
    "CUMMINSIND.NS", "SIEMENS.NS", "ABB.NS", "CGPOWER.NS", "BHEL.NS",
    "LUPIN.NS", "AUROPHARMA.NS", "BIOCON.NS", "TORNTPHARM.NS", "ALKEM.NS",
    "MAXHEALTH.NS", "FORTIS.NS", "SYNGENE.NS", "LAURUSLABS.NS", "GLENMARK.NS",
    "ABCAPITAL.NS", "MANAPPURAM.NS", "LTF.NS", "LICHSGFIN.NS", "BANDHANBNK.NS",
    "RBLBANK.NS", "CUB.NS", "INDUSTOWER.NS", "IDEA.NS", "TATACOMM.NS",
    "PERSISTENT.NS", "COFORGE.NS", "MPHASIS.NS", "KPITTECH.NS", "TATAELXSI.NS",
    "OFSS.NS", "INDIAMART.NS", "NAUKRI.NS", "NYKAA.NS", "POLICYBZR.NS",
    "PAYTM.NS", "DELHIVERY.NS", "IRFC.NS", "RVNL.NS", "MAZDOCK.NS",
    "COCHINSHIP.NS", "SOLARINDS.NS", "DEEPAKNTR.NS", "ATUL.NS", "AARTIIND.NS",
    "CHAMBLFERT.NS", "COROMANDEL.NS", "GNFC.NS", "IGL.NS", "MGL.NS",
    "PETRONET.NS", "HINDPETRO.NS", "NMDC.NS", "VEDL.NS", "NATIONALUM.NS",
    "SAIL.NS", "JINDALSTEL.NS", "APLAPOLLO.NS", "DALBHARAT.NS", "SHREECEM.NS",
    "RAMCOCEM.NS", "ACC.NS", "AMBUJACEM.NS", "JKCEMENT.NS", "DABUR.NS",
    "MARICO.NS", "GODREJCP.NS", "COLPAL.NS", "TATACONSUM.NS", "VBL.NS",
    "UNITDSPR.NS", "UBL.NS", "PAGEIND.NS", "MANYAVAR.NS", "ABFRL.NS",
    "JUBLFOOD.NS", "DEVYANI.NS", "WESTLIFE.NS", "DMART.NS", "CONCOR.NS",
    "INDIGO.NS", "DIXON.NS", "KAYNES.NS", "AMBER.NS",
]
DEFAULT_FNO_TICKERS = list(dict.fromkeys(DEFAULT_FNO_TICKERS))

INDEX_TICKERS: List[str] = [
    "^NSEI",
    "^NSEBANK",
    "^CNXFIN",
    "^CNXMIDCP",
    "^CNXIT",
    "^CNXAUTO",
    "^CNXPHARMA",
    "^CNXFMCG",
    "^CNXMETAL",
]

SWING_CANDIDATE_TICKERS: List[str] = list(dict.fromkeys(DEFAULT_FNO_TICKERS + [
    "RELIANCE.NS", "TCS.NS", "HDFCBANK.NS", "ICICIBANK.NS", "INFY.NS",
    "SBIN.NS", "BHARTIARTL.NS", "AXISBANK.NS", "LT.NS", "M&M.NS",
    "SUNPHARMA.NS", "TITAN.NS", "TRENT.NS", "BEL.NS", "HAL.NS",
    "PERSISTENT.NS", "COFORGE.NS", "KPITTECH.NS", "DIXON.NS", "KAYNES.NS",
    "TVSMOTOR.NS", "EICHERMOT.NS", "CHOLAFIN.NS", "SHRIRAMFIN.NS", "RECLTD.NS",
    "PFC.NS", "RVNL.NS", "MAZDOCK.NS", "INDIGO.NS", "MAXHEALTH.NS",
    "POLYCAB.NS", "SIEMENS.NS", "ABB.NS", "CGPOWER.NS", "JINDALSTEL.NS",
]))

INVESTMENT_CANDIDATE_TICKERS: List[str] = list(dict.fromkeys(DEFAULT_FNO_TICKERS + [
    "RELIANCE.NS", "TCS.NS", "HDFCBANK.NS", "ICICIBANK.NS", "INFY.NS",
    "HINDUNILVR.NS", "ITC.NS", "BHARTIARTL.NS", "KOTAKBANK.NS", "LT.NS",
    "SUNPHARMA.NS", "TITAN.NS", "ASIANPAINT.NS", "MARUTI.NS", "ULTRACEMCO.NS",
    "HCLTECH.NS", "POWERGRID.NS", "NTPC.NS", "COALINDIA.NS", "PIDILITIND.NS",
    "BAJFINANCE.NS", "SBILIFE.NS", "HDFCLIFE.NS", "BRITANNIA.NS", "DABUR.NS",
    "TRENT.NS", "DMART.NS", "SIEMENS.NS", "ABB.NS", "CUMMINSIND.NS",
]))

TIMEFRAME_SPECS: List[Tuple[str, str, str]] = [
    ("1mo", "5y", "Run Monthly Scanner"),
    ("1w", "3y", "Run Weekly Scanner"),
    ("1d", "1y", "Run Day Scanner"),
    ("30m", "30d", "Run 30min Scanner"),
    ("5m", "5d", "Run 5min Scanner"),
]


PAID_FNO_TIMEFRAMES = ["5m", "10m", "15m", "30m", "1h", "4h", "1d", "1w", "1mo"]
PAID_FNO_PERIODS = {"5m":"1mo","10m":"1mo","15m":"1mo","30m":"30d","1h":"30d","4h":"30d","1d":"1y","1w":"3y","1mo":"5y"}

def _resample_nse_intraday(df: pd.DataFrame, minutes: int, source_minutes: Optional[int] = None,
                           completed_as_of: Optional[pd.Timestamp] = None) -> pd.DataFrame:
    """Aggregate from each NSE session open, including special trading days.

    For scanner-only aggregates, require the source candles through the end of
    the bucket. A delayed feed must not turn a partial bucket into a signal.
    Charts may still display the currently forming bucket.
    """
    cols = ["Open", "High", "Low", "Close", "Volume"]
    if df is None or df.empty:
        return pd.DataFrame(columns=cols)
    if isinstance(df.index, pd.DatetimeIndex) and df.index.tz is None:
        df = df.copy()
        df.index = scanner_engine._as_ist(df.index)
    work = df if isinstance(df.index, pd.DatetimeIndex) and list(df.columns) == cols else _normalize_single_ohlcv(df)
    if work.empty:
        return work
    idx = scanner_engine._as_ist(work.index)
    start, session_end = nse.bounds(idx)
    elapsed = idx - start
    valid = (idx >= start) & (idx < session_end) & ~idx.duplicated(keep="last")
    if source_minutes is not None:
        valid &= elapsed % pd.Timedelta(minutes=source_minutes) == pd.Timedelta(0)
    work = work.loc[valid].copy()
    if work.empty:
        return work
    idx = idx[valid]
    work.index = idx
    width = pd.Timedelta(minutes=minutes)
    bucket = start[valid] + (elapsed[valid] // width) * width
    if completed_as_of is not None and source_minutes is not None:
        completed_as_of = nse.as_ist(completed_as_of)
        session_end = session_end[valid]
        source_end = idx + pd.Timedelta(minutes=source_minutes)
        source_end = source_end.where(source_end <= session_end, session_end)
        good = source_end <= completed_as_of
        work, idx, bucket, source_end = work.loc[good], idx[good], bucket[good], source_end[good]
        if work.empty:
            return work
    if idx.equals(pd.DatetimeIndex(bucket)) and (source_minutes is None or source_minutes == minutes):
        return work
    bars = work.groupby(bucket, sort=True).agg({"Open":"first", "High":"max", "Low":"min", "Close":"last", "Volume":"sum"})
    if completed_as_of is not None and source_minutes is not None:
        # A full aggregate needs every expected base timestamp, not merely a wall-clock close.
        last_source = pd.Series(source_end, index=bucket).groupby(level=0).max().reindex(bars.index)
        count = pd.Series(1, index=bucket).groupby(level=0).sum().reindex(bars.index)
        end = bars.index + pd.Timedelta(minutes=minutes)
        _, session_end = nse.bounds(bars.index)
        end = end.where(end <= session_end, session_end)
        expected_count = np.ceil((end - bars.index) / pd.Timedelta(minutes=source_minutes))
        bars = bars.loc[(end <= completed_as_of) & (last_source.to_numpy() >= end.to_numpy()) & (count.to_numpy() >= expected_count)]
    return bars.dropna(subset=["Open", "High", "Low", "Close"])


def _fetch_paid_timeframe(tickers: List[str], timeframe: str,
                          completed_as_of: Optional[pd.Timestamp] = None, *, recover_stale=True, recovery_limit=None) -> Dict[str, pd.DataFrame]:
    # 30m/1h built from 15m bars: native Yahoo intervals can be clock-aligned,
    # not NSE-session-aligned. This preserves the intended 09:15 candle windows.
    spec = {"5m":("5m",5,5), "10m":("5m",5,10), "15m":("15m",15,15),
            "30m":("15m",15,30), "1h":("15m",15,60), "4h":("5m",5,240)}
    if timeframe in spec:
        source, base, mins = spec[timeframe]
        fetch = _scan_batch_ohlcv if completed_as_of is not None else fetch_batch_ohlcv
        raw = (fetch(tickers, interval=source, period=PAID_FNO_PERIODS[timeframe], completed_only=True, cutoff=completed_as_of)
               if completed_as_of is not None else fetch(tickers, interval=source, period=PAID_FNO_PERIODS[timeframe]))
        # Replace each frame in place to avoid retaining both full maps.
        for t in raw:
            raw[t] = _resample_nse_intraday(raw[t], mins, base, completed_as_of)
        if completed_as_of is not None and recover_stale:
            raw = _recover_stale_intraday(tickers, raw, timeframe, source, base, mins, completed_as_of, max_pending=recovery_limit)
        return raw
    source_interval = {"1w":"1wk"}.get(timeframe, timeframe)
    fetch = _scan_batch_ohlcv if completed_as_of is not None else fetch_batch_ohlcv
    return (fetch(tickers, interval=source_interval, period=PAID_FNO_PERIODS[timeframe], completed_only=True, cutoff=completed_as_of)
            if completed_as_of is not None else fetch(tickers, interval=source_interval, period=PAID_FNO_PERIODS[timeframe]))


# Bounded, completed-candle-only fallback cache. Retain successes between
# automatic retries, and rotate through failed symbols instead of retrying
# the same first six indefinitely. All heavy scans use SCAN_LOCK.
_INTRADAY_RECOVERED = {}
_INTRADAY_RETRY_AFTER = {}
_INTRADAY_RECOVERY_MAX_BYTES = 16 * 1024 * 1024


def _recover_stale_intraday(tickers: List[str], frames: Dict[str, pd.DataFrame],
                            timeframe: str, source: str, base: int, mins: int,
                            cutoff: pd.Timestamp, *, max_pending=None) -> Dict[str, pd.DataFrame]:
    """Try Angel history for genuinely stale/missing symbols, even in a large scan.

    Use a complete history from one provider rather than splice two feeds, and
    only replace a frame when it actually contains the expected completed bar.
    The budget limits starting more requests, not an already-running API call.
    """
    expected = scanner_engine.expected_completed_end(timeframe, cutoff)
    if expected is None:
        return frames
    logger = logging.getLogger("imt.market_data")

    def is_fresh(frame):
        if frame is None or frame.empty:
            return False
        clean = scanner_engine._clean(frame)
        if clean.empty:
            return False
        return scanner_engine.candle_end_times(clean.index[-1:], timeframe)[-1] == expected

    stamp = time_module.monotonic()
    if max_pending is not None:
        # Reuse only verified histories for this exact timeframe/candle.
        for key, entry in list(_INTRADAY_RECOVERED.items()):
            if entry[0] <= stamp:
                _INTRADAY_RECOVERED.pop(key, None)
        for key, until in list(_INTRADAY_RETRY_AFTER.items()):
            if until + 345600 <= stamp:
                _INTRADAY_RETRY_AFTER.pop(key, None)
        for t in dict.fromkeys(tickers):
            key = (timeframe, str(expected), t)
            cached = _INTRADAY_RECOVERED.get(key)
            if not is_fresh(frames.get(t)) and cached and is_fresh(cached[1]):
                frames[t] = cached[1].copy()
    pending = [t for t in dict.fromkeys(tickers) if not is_fresh(frames.get(t))]
    if not pending:
        logger.info("%s scan: all %d symbols have candle ending %s", timeframe, len(tickers), expected)
        return frames
    logger.info("%s scan: expected close %s; %d/%d symbols stale or missing before retry",
                timeframe, expected, len(pending), len(tickers))
    total_pending = len(pending)
    if max_pending is not None:
        pending = [t for t in pending if _INTRADAY_RETRY_AFTER.get((timeframe, str(expected), t), 0) <= stamp]
        pending.sort(key=lambda t: _INTRADAY_RETRY_AFTER.get((timeframe, str(expected), t), 0))
        pending = pending[:max(0, int(max_pending))]
        if not pending:
            logger.warning("%s automatic freshness retry cooling down: %d stale/missing", timeframe, total_pending)
            return frames
        logger.warning("%s automatic freshness recovery: attempting up to %d of %d stale/missing; expected %s", timeframe, len(pending), total_pending, expected)
    if not angel_data.is_enabled():
        logger.warning("%s freshness retry unavailable: Angel One is not configured", timeframe)
        return frames
    # Angel historical calls are globally throttled by angel_data. A broad
    # stale Yahoo response may still require many calls; do not multiply them
    # through concurrent scans or retry indefinitely.
    retry_started = time_module.monotonic()
    deadline = retry_started + (90.0 if max_pending is None else 5.0)
    recovered = attempts = failures = 0
    # Recover symbols with existing history first; missing symbols follow.
    pending.sort(key=lambda t: t not in frames or frames[t].empty)
    from concurrent.futures import ThreadPoolExecutor

    def _fetch_alt(tk):
        try:
            return angel_data.fetch_ohlcv(tk, source, PAID_FNO_PERIODS[timeframe],
                                          normalizer=_normalize_single_ohlcv)
        except Exception as exc:
            logger.warning("%s freshness retry failed for %s: %s", timeframe, tk, type(exc).__name__)
            return None

    # Speed: overlap network latency three symbols at a time. angel_data._throttle
    # still spaces request starts globally, so the request rate is not increased.
    _WAVE = max(1, min(3, int(os.environ.get("IMT_STALE_WAVE", "3"))))
    for wave_start in range(0, len(pending), _WAVE):
        if time_module.monotonic() >= deadline or failures >= 5 or angel_data.history_quota_wait() > 0:
            break
        wave = pending[wave_start:wave_start + _WAVE]
        attempts += len(wave)
        if max_pending is not None:
            for ticker in wave:
                _INTRADAY_RETRY_AFTER[(timeframe, str(expected), ticker)] = time_module.monotonic() + 3600
        with ThreadPoolExecutor(max_workers=_WAVE) as pool:
            fetched = list(pool.map(_fetch_alt, wave))
        for ticker, alternate in zip(wave, fetched):
            if failures >= 5:
                break
            try:
                if alternate is None or alternate.empty:
                    failures += 1
                    continue
                alternate = _resample_nse_intraday(alternate, mins, base, cutoff)
                old = frames.get(ticker)
                # Avoid replacing useful history with a short/truncated response.
                old_count = len(old) if old is not None else 0
                min_history = max(scanner_engine.MIN_BARS, min(200, old_count), int(old_count * 0.90))
                if not is_fresh(alternate) or len(alternate) < min_history:
                    failures += 1
                    continue
                frames[ticker] = alternate
                if max_pending is not None:
                    size = int(alternate.memory_usage(index=True, deep=True).sum())
                    if size <= _INTRADAY_RECOVERY_MAX_BYTES:
                        key = (timeframe, str(expected), ticker)
                        _INTRADAY_RECOVERED.pop(key, None)
                        while _INTRADAY_RECOVERED and (sum(v[2] for v in _INTRADAY_RECOVERED.values()) + size > _INTRADAY_RECOVERY_MAX_BYTES):
                            _INTRADAY_RECOVERED.pop(next(iter(_INTRADAY_RECOVERED)))
                        _INTRADAY_RECOVERED[key] = (time_module.monotonic() + 345600, alternate.copy(), size)
                recovered += 1
                failures = 0
            except Exception as exc:
                failures += 1
                logger.warning("%s freshness retry failed for %s: %s", timeframe, ticker, type(exc).__name__)
    logger.warning("%s freshness retry: recovered %d/%d; attempted %d; %d still stale or missing; expected %s; elapsed %.2fs",
                timeframe, recovered, total_pending, attempts, total_pending-recovered, expected, time_module.monotonic() - retry_started)
    return frames

SIGNAL_COLUMNS: List[str] = [
    "Ticker",
    "Timeframe",
    "Timestamp",
    "Pattern",
    "Close",
    "ConsolidationHigh",
    "ConsolidationLow",
    "ConsolRangePct",
    "StopLoss",
    "Target1R",
    "Target2R",
    "RiskPct",
    "StructPos",
    "Source",
    "Direction",
    "TechnicalScore",
    "Grade",
    "PremiumTier",
    "MomentumSpike",
    "MomentumSpikeBonus",
    "PriceActionScore",
    "EntryPattern",
    "StructureScore",
    "TierChecks",
    "PriorRedRun",
    "RedLegScore",
    "RedLegPct",
    "RecapturePct",
    "VolVsRunBars",
    *scanner_engine.ACCELERATION_FIELDS,
]

OPEN_RSS_FEEDS: List[Tuple[str, str]] = [
    ("Moneycontrol", "https://www.moneycontrol.com/rss/latestnews.xml"),
    ("Moneycontrol", "https://www.moneycontrol.com/rss/marketreports.xml"),
    ("Business Standard", "https://www.business-standard.com/rss/markets-106.rss"),
    ("Business Standard", "https://www.business-standard.com/rss/finance-103.rss"),
    ("Mint", "https://www.livemint.com/rss/markets"),
    ("Mint", "https://www.livemint.com/rss/companies"),
]


@dataclass
class ScannerConfig:
    tickers: List[str] = field(default_factory=lambda: list(DEFAULT_FNO_TICKERS))
    timeframe_periods: Dict[str, str] = field(
        default_factory=lambda: {
            "5m": "5d",
            "30m": "30d",
            "1d": "1y",
            "1w": "3y",
            "1mo": "5y",
        }
    )
    consol_lookback: int = 10
    bottom_lookback: int = 20
    max_consolidation_range_pct: float = 8.0
    batch_size: int = 40
    latest_only: bool = True
    recent_bars_fallback: int = 1
    include_intraday_fallback: bool = True


def _safe_concat(frames: Iterable[pd.DataFrame], columns: Optional[List[str]] = None) -> pd.DataFrame:
    valid = [f for f in frames if f is not None and not f.empty]
    if not valid:
        return pd.DataFrame(columns=columns or SIGNAL_COLUMNS)
    cleaned = [f.dropna(axis=1, how="all") for f in valid]
    cleaned = [f for f in cleaned if not f.empty]
    if not cleaned:
        return pd.DataFrame(columns=columns or SIGNAL_COLUMNS)
    out = pd.concat(cleaned, ignore_index=True)
    if columns:
        for col in columns:
            if col not in out.columns:
                out[col] = np.nan
        out = out[columns]
    return out


def _normalize_single_ohlcv(df: pd.DataFrame) -> pd.DataFrame:
    if df is None or df.empty:
        return pd.DataFrame(columns=["Open", "High", "Low", "Close", "Volume"])

    out = df.copy()
    if isinstance(out.columns, pd.MultiIndex):
        out.columns = out.columns.get_level_values(0)

    out = out.loc[:, ~out.columns.duplicated()]
    required = ["Open", "High", "Low", "Close"]
    for col in required:
        if col not in out.columns:
            return pd.DataFrame(columns=["Open", "High", "Low", "Close", "Volume"])
    if "Volume" not in out.columns:
        out["Volume"] = 0.0

    out = out[["Open", "High", "Low", "Close", "Volume"]].copy()
    for col in ["Open", "High", "Low", "Close", "Volume"]:
        out[col] = pd.to_numeric(out[col], errors="coerce")
    out = out.dropna(subset=required)
    if out.empty:
        return out

    idx = pd.to_datetime(out.index, errors="coerce")
    valid_mask = ~idx.isna()
    out = out.loc[valid_mask].copy()
    idx = idx[valid_mask]

    if getattr(idx, "tz", None) is None:
        idx = idx.tz_localize("UTC").tz_convert(IST)
    else:
        idx = idx.tz_convert(IST)

    out.index = idx
    out = out.sort_index()
    out = out[~out.index.duplicated(keep="last")]
    return out


def _extract_ticker_slice(raw: pd.DataFrame, ticker: str, total_tickers: int) -> pd.DataFrame:
    if raw is None or raw.empty:
        return pd.DataFrame()

    if isinstance(raw.columns, pd.MultiIndex):
        lvl0 = set(raw.columns.get_level_values(0))
        lvl1 = set(raw.columns.get_level_values(1))
        if ticker in lvl0:
            return raw[ticker]
        if ticker in lvl1:
            return raw.xs(ticker, level=1, axis=1)
        return pd.DataFrame()

    if total_tickers == 1:
        return raw
    return pd.DataFrame()


def _angel_first_history(tickers, interval, period, validator=None):
    """Prefer Angel for each eligible missing history; reject stale data before fallback."""
    if not tickers or not angel_data.is_enabled():
        return {}
    started = time_module.perf_counter()
    raw = angel_data.fetch_many(list(tickers), interval, period, normalizer=_normalize_single_ohlcv)
    accepted = {}
    for t, frame in raw.items():
        if frame is None or frame.empty:
            continue
        if validator is not None and not validator(frame):
            continue
        accepted[t] = frame
    logging.getLogger("imt.market_data").warning(
        "ANGEL FIRST %s: accepted=%d/%d returned=%d fallback=%d elapsed=%.2fs quota_wait=%.1fs",
        interval, len(accepted), len(tickers), len(raw), len(tickers)-len(accepted),
        time_module.perf_counter()-started, angel_data.history_quota_wait())
    return accepted


def fetch_batch_ohlcv(
    tickers: List[str],
    interval: str,
    period: str,
    batch_size: int = 40,
    _prefer_angel: Optional[bool] = None,
) -> Dict[str, pd.DataFrame]:
    """Fetch Angel first, then Yahoo only for unresolved symbols (or explicit recovery)."""
    results: Dict[str, pd.DataFrame] = {}
    clean_tickers = list(dict.fromkeys(
        str(ticker).strip().upper() for ticker in tickers if str(ticker).strip()
    ))
    if not clean_tickers:
        return results

    # Explicit False is reserved for a fallback that already attempted Angel.
    if _prefer_angel is not False:
        results.update(_angel_first_history(clean_tickers, interval, period))
        clean_tickers = [t for t in clean_tickers if t not in results]
        if not clean_tickers:
            return results

    batch_size = max(1, min(int(batch_size), int(os.environ.get("IMT_YF_BATCH_MAX", "24"))))
    # Serialise Yahoo batch invocations across Streamlit sessions, while keeping
    # a small internal worker pool. Do not redirect process-global stdout/stderr.
    yahoo_started = time_module.perf_counter()
    before_yahoo = len(results)
    with scanner_engine.YAHOO_LOCK:
        for i in range(0, len(clean_tickers), batch_size):
            batch = clean_tickers[i:i + batch_size]
            try:
                raw = yf.download(
                    tickers=" ".join(batch), period=period, interval=interval,
                    group_by="ticker", threads=max(1, min(8, int(os.environ.get("IMT_YF_THREADS", "6")))), auto_adjust=False,
                    progress=False, timeout=12,
                )
            except Exception as exc:
                logging.getLogger("imt.market_data").warning(
                    "Yahoo batch failed (%s, %s): %s", interval, ",".join(batch[:5]), exc)
                continue
            if raw is None or raw.empty:
                continue
            for ticker in batch:
                try:
                    normalized = _normalize_single_ohlcv(_extract_ticker_slice(raw, ticker, len(batch)))
                    if not normalized.empty:
                        results[ticker] = normalized
                except Exception as exc:
                    logging.getLogger("imt.market_data").warning("Could not normalize %s: %s", ticker, exc)
            del raw

    logging.getLogger("imt.market_data").warning("Yahoo history %s: %d/%d symbols, %.2fs (including lock wait)", interval, len(results)-before_yahoo, len(clean_tickers), time_module.perf_counter()-yahoo_started)
    return results


# Shared candle-keyed per-symbol cache. Never retain a forming or stale candle
# as fresh. Every new supported history prefers Angel; existing caches are reused.
_CLOSED_BATCH_CACHE = {}
_HISTORY_RETRY_AFTER = {}
_CLOSED_SCAN_CACHE = {}
_CLOSED_CACHE_LOCK = threading.RLock()
_CLOSED_BATCH_MAX_BYTES = 32 * 1024 * 1024


def _verified_completed_history(frame, tf, cutoff, expected):
    """Accept only real, valid OHLCV at the requested completed boundary."""
    if frame is None or frame.empty or expected is None:
        return None
    bars = scanner_engine.completed_bars(frame, tf, cutoff)
    if bars.empty or scanner_engine._clean(bars.tail(1)).empty:
        return None
    if tf == '1d' and len(bars) < scanner_engine.MIN_BARS:
        return None
    if scanner_engine.candle_end_times(bars.index[-1:], tf)[0] != expected:
        return None
    return bars


# A separate daily fallback uses the existing Angel request throttle. Do not
# accept a nonempty but stale Angel response or splice two providers' prices.
_ANGEL_DAILY_RECOVERY_LOCK = threading.Lock()
_ANGEL_DAILY_RECOVERY_PAUSE_UNTIL = 0.0
# Track attempt times by completed session, not by position in a stock list.
_ANGEL_DAILY_ATTEMPTS = {}
# Daily Live successes survive the overnight retry interval and are shared by
# the 60-stock and full-universe selections, but never across session dates.
_DAILY_LIVE_SESSION_HISTORY = {}
_DAILY_LIVE_SESSION_MAX_BYTES = 16 * 1024 * 1024


def _recover_daily_from_angel(tickers, period, cutoff, expected):
    global _ANGEL_DAILY_RECOVERY_PAUSE_UNTIL
    from concurrent.futures import ThreadPoolExecutor
    logger = logging.getLogger('imt.market_data')
    if not tickers:
        return {}
    if not angel_data.is_enabled():
        logger.warning('DAILY ANGEL RECOVERY unavailable: Angel One credentials not configured')
        return {}
    recovered = {}
    attempted = 0
    consecutive_bad = 0
    with _ANGEL_DAILY_RECOVERY_LOCK:
        started = time_module.monotonic()
        if started < _ANGEL_DAILY_RECOVERY_PAUSE_UNTIL:
            logger.warning('DAILY ANGEL RECOVERY cooldown; %d pending', len(tickers))
            return recovered
        session = str(expected)
        for k in list(_ANGEL_DAILY_ATTEMPTS):
            if k[0] != session:
                _ANGEL_DAILY_ATTEMPTS.pop(k, None)
        # Never let a few failing leading tickers starve the remaining universe.
        tickers = sorted(dict.fromkeys(tickers), key=lambda t: _ANGEL_DAILY_ATTEMPTS.get((session, period, t), -1.0))
        logger.warning('DAILY ANGEL RECOVERY START pending=%d expected=%s first=%s', len(tickers), expected, tickers[0])
        def get_one(ticker):
            try:
                frame = angel_data.fetch_ohlcv(ticker, '1d', period,
                                               normalizer=_normalize_single_ohlcv)
                bars = _verified_completed_history(frame, '1d', cutoff, expected)
                if bars is not None and len(bars) >= scanner_engine.MIN_BARS:
                    return ticker, bars
                logger.info('DAILY ANGEL RECOVERY rejected %s rows=%d last=%s expected=%s',
                            ticker, len(frame) if frame is not None else 0,
                            frame.index[-1] if frame is not None and not frame.empty else None, expected)
            except Exception as exc:
                logger.warning('DAILY ANGEL RECOVERY error %s: %s', ticker, type(exc).__name__)
            return ticker, None
        # Three in-flight requests maximum; the existing Angel client keeps its
        # global 0.4-second request spacing. Bound request starts, not network time.
        market_now = pd.Timestamp.now(tz=IST)
        market_active = nse.is_market_open(market_now)
        recovery_budget = 12 if market_active else 120
        with ThreadPoolExecutor(max_workers=3) as pool:
            for i in range(0, len(tickers), 3):
                if time_module.monotonic() - started >= recovery_budget or consecutive_bad >= 5:
                    break
                wave = tickers[i:i+3]
                attempted += len(wave)
                for ticker in wave:
                    _ANGEL_DAILY_ATTEMPTS[(session, period, ticker)] = time_module.monotonic()
                for ticker, bars in pool.map(get_one, wave):
                    if bars is not None:
                        recovered[ticker] = bars
                        consecutive_bad = 0
                    else:
                        consecutive_bad += 1
                if attempted % 30 == 0:
                    logger.info('DAILY ANGEL RECOVERY progress attempted=%d/%d recovered=%d',
                                attempted, len(tickers), len(recovered))
        if consecutive_bad >= 5:
            _ANGEL_DAILY_RECOVERY_PAUSE_UNTIL = time_module.monotonic() + 120
        logger.warning('DAILY ANGEL RECOVERY DONE recovered=%d/%d attempted=%d elapsed=%.2fs',
                       len(recovered), len(tickers), attempted, time_module.monotonic()-started)
    return recovered


def _recover_calendar_history(tickers, interval, period, cutoff, expected, batch_size):
    """Retry rejected calendar histories with explicit exchange-session dates.

    A Yahoo period response can be nonempty yet omit the last trading date.
    Do not splice provider histories, synthesize candles, or relax freshness.
    """
    tf = {'1wk': '1w'}.get(interval, interval)
    if tf not in {'1d', '1w', '1mo'} or not tickers:
        return {}
    match = re.fullmatch(r'(\d+)(d|mo|y)', str(period).lower())
    if match is None:
        return {}
    n, unit = int(match.group(1)), match.group(2)
    offset = pd.DateOffset(**{{'d':'days','mo':'months','y':'years'}[unit]: n})
    day = pd.Timestamp(expected).normalize()
    start = (day - offset).date().isoformat()
    end = (day + pd.Timedelta(days=1)).date().isoformat()
    logger = logging.getLogger('imt.market_data')
    recovered = {}
    batch_size = max(1, min(24, int(batch_size)))
    logger.warning('CALENDAR RECOVERY %s pending=%d start=%s end_exclusive=%s expected=%s',
                   tf, len(tickers), start, end, expected)
    for i in range(0, len(tickers), batch_size):
        batch = tickers[i:i+batch_size]
        try:
            with scanner_engine.YAHOO_LOCK:
                raw = yf.download(tickers=' '.join(batch), start=start, end=end,
                    interval=interval, group_by='ticker', threads=3, auto_adjust=False,
                    ignore_tz=True, progress=False, timeout=12)
        except Exception as exc:
            logger.warning('CALENDAR RECOVERY batch failed %s: %s', batch[0], type(exc).__name__)
            continue
        for t in batch:
            try:
                frame = _normalize_single_ohlcv(_extract_ticker_slice(raw, t, len(batch)))
                bars = _verified_completed_history(frame, tf, cutoff, expected)
                if bars is not None:
                    recovered[t] = bars
                else:
                    logger.info('CALENDAR RECOVERY rejected %s rows=%d last=%s expected=%s',
                                t, len(frame), frame.index[-1] if not frame.empty else None, expected)
            except Exception as exc:
                logger.warning('CALENDAR RECOVERY rejected %s: %s', t, type(exc).__name__)
    logger.warning('CALENDAR RECOVERY DONE %s recovered=%d/%d', tf, len(recovered), len(tickers))
    return recovered


# Same-provider intraday rolling history. The initial full-period Yahoo response
# defines the historical window for this session; subsequent candles replace
# today's entire verified prefix. Never splice Angel into Yahoo, and never carry
# a seed into another exchange date. Bounded RAM, no change to strategy formulas.
_YAHOO_SESSION_SEEDS = {}
_YAHOO_SESSION_MAX_BYTES = 24 * 1024 * 1024


def _yahoo_session_history(tickers, interval, period, batch_size, cutoff, expected):
    logger = logging.getLogger('imt.market_data')
    day = nse.as_ist(cutoff).normalize()
    # Before the first close / after the session, use original full fetch.
    if (expected.normalize() != day or not nse.is_market_open(cutoff)
            or os.environ.get('IMT_INCREMENTAL_YAHOO', '1') == '0'):
        return fetch_batch_ohlcv(tickers, interval, period, batch_size, _prefer_angel=False)
    with _CLOSED_CACHE_LOCK:
        for k in list(_YAHOO_SESSION_SEEDS):
            if k[0] != str(day):
                _YAHOO_SESSION_SEEDS.pop(k, None)
        seeds = {t: _YAHOO_SESSION_SEEDS.get((str(day), interval, period, t)) for t in tickers}
    warm = [t for t in tickers if seeds[t] is not None]
    cold = [t for t in tickers if seeds[t] is None]
    result = {}
    # Refresh just today's bars, preserving the original historical window.
    if warm:
        recent = fetch_batch_ohlcv(warm, interval, '1d', batch_size, _prefer_angel=False)
        for t in warm:
            seed = seeds[t]
            today = recent.get(t)
            if today is None or today.empty:
                cold.append(t)
                continue
            today = today.loc[today.index.normalize() == day]
            today = scanner_engine.completed_bars(today, interval, cutoff)
            old_today = seed.loc[seed.index.normalize() == day]
            old_today = scanner_engine.completed_bars(old_today, interval, cutoff)
            # Missing historical prefix, latest source candle or any source bar
            # in the current session => full history fallback, not fake OHLCV.
            start, _ = nse.session(day.date())
            grid = pd.date_range(start, expected, inclusive="left",
                                 freq=f'{scanner_engine.INTRADAY_TFS[interval]}min')
            if (today.empty or len(grid) == 0 or not grid.isin(today.index).all()
                    or not old_today.index.isin(today.index).all()
                    or _verified_completed_history(today, interval, cutoff, expected) is None
                    or len(scanner_engine._clean(today)) != len(today)):
                cold.append(t)
                continue
            result[t] = pd.concat([seed.loc[seed.index.normalize() < day], today]).sort_index()
    if cold:
        result.update(fetch_batch_ohlcv(cold, interval, period, batch_size, _prefer_angel=False))
    with _CLOSED_CACHE_LOCK:
        for t, frame in result.items():
            if frame is None or frame.empty:
                continue
            bars = _verified_completed_history(frame, interval, cutoff, expected)
            if bars is None or not (bars.index.normalize() < day).any():
                continue
            k = (str(day), interval, period, t)
            _YAHOO_SESSION_SEEDS.pop(k, None)
            _YAHOO_SESSION_SEEDS[k] = bars.copy()
        size = sum(int(v.memory_usage(index=True, deep=True).sum()) for v in _YAHOO_SESSION_SEEDS.values())
        while _YAHOO_SESSION_SEEDS and size > _YAHOO_SESSION_MAX_BYTES:
            v = _YAHOO_SESSION_SEEDS.pop(next(iter(_YAHOO_SESSION_SEEDS)))
            size -= int(v.memory_usage(index=True, deep=True).sum())
    logger.warning('YAHOO SESSION HISTORY %s %s incremental=%d full=%d requested=%d',
                   interval, period, len(warm)-len([t for t in cold if t in seeds and seeds[t] is not None]), len(cold), len(tickers))
    return result


def _scan_batch_ohlcv(tickers, interval, period, batch_size=40, *, completed_only=False, cutoff=None, cache_namespace=None):
    now = pd.Timestamp.now(tz=IST)
    cutoff = now if cutoff is None else cutoff
    active = nse.is_market_open(now)
    if active and not completed_only:
        return fetch_batch_ohlcv(tickers, interval, period, batch_size)
    tf = {"1wk":"1w", "60m":"1h"}.get(interval, interval)
    expected = scanner_engine.expected_completed_end(tf, cutoff)
    if expected is None:
        return fetch_batch_ohlcv(tickers, interval, period, batch_size)
    tickers = list(dict.fromkeys(tickers))
    angel_first_daily = completed_only and tf == "1d"
    prefer_angel = True
    # Keep completed daily Angel-first data separate from other cache policies.
    key = (tuple(tickers), interval, period, batch_size, str(expected), str(now.date()),
           bool(completed_only), bool(active), prefer_angel, angel_data.is_enabled(), angel_first_daily)
    if cache_namespace is not None:
        key += (cache_namespace,)
    stamp = time_module.monotonic()
    with _CLOSED_CACHE_LOCK:
        for k, entry in list(_CLOSED_BATCH_CACHE.items()):
            if entry[0] <= stamp:
                _CLOSED_BATCH_CACHE.pop(k, None)
        entry = _CLOSED_BATCH_CACHE.get(key)
        saved = entry[1] if entry else {}
        result = {t: df.copy() for t, df in saved.items()}
        # Share only identical interval, period, cutoff boundary, session and
        # provider policy. Never share across official-close cache namespaces.
        if completed_only:
            for other_key, other_entry in _CLOSED_BATCH_CACHE.items():
                if other_key != key and other_key[1:] == key[1:]:
                    for t in tickers:
                        if t not in result and t in other_entry[1]:
                            result[t] = other_entry[1][t].copy()
        daily_live = angel_first_daily and cache_namespace == 'daily_live_final_close_v6'
        if daily_live or (angel_first_daily and cache_namespace is None and expected.date() < now.date()):
            # Publication-window protection is retained by the scheduler.
            # Keep only the same verified closing session and requested period.
            for k in list(_DAILY_LIVE_SESSION_HISTORY):
                if k[0] != str(expected):
                    _DAILY_LIVE_SESSION_HISTORY.pop(k, None)
            for t in tickers:
                prior = _DAILY_LIVE_SESSION_HISTORY.get((str(expected), period, t))
                if t not in result and prior is not None:
                    bars = _verified_completed_history(prior, tf, cutoff, expected)
                    if bars is not None:
                        result[t] = bars.copy()
    missing = [t for t in tickers if t not in result]
    with _CLOSED_CACHE_LOCK:
        for old, until in list(_HISTORY_RETRY_AFTER.items()):
            if until <= stamp:
                _HISTORY_RETRY_AFTER.pop(old, None)
        requested = [t for t in missing if (key, t) not in _HISTORY_RETRY_AFTER]
    if requested:
        # A fresh verified Angel result is retained, never overwritten or spliced
        # with Yahoo. Existing Yahoo-only session seeds remain a fallback cache.
        validator = (lambda frame: _verified_completed_history(frame, tf, cutoff, expected) is not None) if completed_only else None
        fetched = _angel_first_history(requested, interval, period, validator)
        pending = [t for t in requested if t not in fetched]
        if pending:
            if completed_only and active and interval in {'5m', '15m'}:
                fetched.update(_yahoo_session_history(pending, interval, period, batch_size, cutoff, expected))
            else:
                fetched.update(fetch_batch_ohlcv(pending, interval, period, batch_size, _prefer_angel=False))
        if completed_only and tf in {'1d', '1w', '1mo'}:
            rejected = [t for t in requested
                        if _verified_completed_history(fetched.get(t), tf, cutoff, expected) is None]
            if rejected:
                sample = fetched.get(rejected[0])
                logging.getLogger('imt.market_data').warning(
                    'CALENDAR VALIDATION %s rejected=%d/%d sample=%s last=%s expected=%s',
                    tf, len(rejected), len(requested), rejected[0],
                    sample.index[-1] if sample is not None and not sample.empty else None, expected)
                if rejected:
                    fetched.update(_recover_calendar_history(rejected, interval, period, cutoff, expected, batch_size))
        result.update(fetched)
        # Store each successful, exactly-current completed history separately.
        saved = {t: frame for t, frame in result.items() if t not in fetched}
        for t, df in fetched.items():
            if df is None or df.empty:
                continue
            bars = scanner_engine.completed_bars(df, tf, cutoff)
            if bars.empty or scanner_engine._clean(bars.tail(1)).empty or scanner_engine.candle_end_times(bars.index[-1:], tf)[0] != expected:
                continue
            if completed_only and tf == '1d' and len(bars) < scanner_engine.MIN_BARS:
                continue
            if not completed_only and len(bars) != len(df):
                continue
            saved[t] = bars.copy() if completed_only else df.copy()
        with _CLOSED_CACHE_LOCK:
            if daily_live:
                for t, frame in saved.items():
                    k = (str(expected), period, t)
                    _DAILY_LIVE_SESSION_HISTORY[k] = frame.copy()
                # Bounded separately from other timeframe caches. 169 daily
                # histories of one year fit well inside this budget.
                size_live = sum(int(f.memory_usage(index=True, deep=True).sum()) for f in _DAILY_LIVE_SESSION_HISTORY.values())
                while _DAILY_LIVE_SESSION_HISTORY and size_live > _DAILY_LIVE_SESSION_MAX_BYTES:
                    oldest = next(iter(_DAILY_LIVE_SESSION_HISTORY))
                    evicted = _DAILY_LIVE_SESSION_HISTORY.pop(oldest)
                    size_live -= int(evicted.memory_usage(index=True, deep=True).sum())
            for t in requested:
                if t not in saved:
                    _HISTORY_RETRY_AFTER[(key, t)] = time_module.monotonic() + 90
        size = sum(int(df.memory_usage(index=True, deep=True).sum()) for df in saved.values())
        if saved and size <= _CLOSED_BATCH_MAX_BYTES:
            with _CLOSED_CACHE_LOCK:
                _CLOSED_BATCH_CACHE.pop(key, None)
                while _CLOSED_BATCH_CACHE and (len(_CLOSED_BATCH_CACHE) >= 8 or sum(v[2] for v in _CLOSED_BATCH_CACHE.values()) + size > _CLOSED_BATCH_MAX_BYTES):
                    _CLOSED_BATCH_CACHE.pop(next(iter(_CLOSED_BATCH_CACHE)))
                # Do not extend already-cached data simply because one symbol failed.
                expiry = entry[0] if entry else stamp + (900 if completed_only else (120 if active and tf in scanner_engine.INTRADAY_TFS else 900))
                _CLOSED_BATCH_CACHE[key] = (expiry, saved, size)
    if completed_only:
        # A nonempty but stale calendar response is not a verified result.
        if tf in {'1d', '1w', '1mo'}:
            result = {t: bars for t, df in result.items()
                      if (bars := _verified_completed_history(df, tf, cutoff, expected)) is not None}
        else:
            result = {t: scanner_engine.completed_bars(df, tf, cutoff) for t, df in result.items()}
    elif not active and tf == "1d":
        # Legacy index snapshots can use live data during a session only.
        result = {t: scanner_engine.completed_bars(df, tf, cutoff) for t, df in result.items()}
    logging.getLogger("imt.market_data").warning("History cache %s: reused %d/%d, requested %d", interval, len(tickers)-len(missing), len(tickers), len(requested))
    return {t: result[t] for t in tickers if t in result}


def _prepare_live_intraday_bars(
    df: pd.DataFrame,
    now_ist: Optional[datetime] = None,
    include_fallback: bool = True,
) -> pd.DataFrame:
    if df is None or df.empty:
        return pd.DataFrame()

    now = nse.as_ist(now_ist)
    idx = scanner_engine._as_ist(df.index)
    starts, closes = nse.bounds(idx)
    valid = (idx >= starts) & (idx < closes) & (idx <= now)
    if not include_fallback:
        valid &= idx.normalize() == now.normalize()
    else:
        valid &= idx >= nse.previous_close(now.date()).normalize()
    return df.loc[valid].sort_index().tail(1)


def _compute_pattern_signals(
    ticker: str,
    timeframe: str,
    df: pd.DataFrame,
    config: ScannerConfig,
    candidate_indices: Optional[pd.DatetimeIndex] = None,
    source_label: str = "live_scanner",
    live_cutoff=None,
) -> pd.DataFrame:
    """Entry-candle scanner (scanner_engine.detect): strong candle out of a base/pullback,
    pivot bounce/reclaim, normal candle <= 7%; separate confirmed spike route. Long and short."""
    if df is None or len(df) < scanner_engine.MIN_BARS:
        return pd.DataFrame(columns=SIGNAL_COLUMNS)
    work = df.copy()
    positions = None
    if candidate_indices is not None:
        common = work.index.intersection(candidate_indices)
        positions = [int(p) for p in work.index.get_indexer(common) if p >= 0]
        if not positions:
            return pd.DataFrame(columns=SIGNAL_COLUMNS)
    rows: List[dict] = []
    signals = scanner_engine.detect(work, timeframe, positions=positions)
    if timeframe == "5m" and source_label == "live_intraday" and live_cutoff is not None:
        extra = scanner_engine.latest_acceleration(work, timeframe, live_cutoff)
        if extra is not None and extra["Timestamp_dt"] == work.index[-1]:
            # Exactly one row for the current candle; no changes to historical scans.
            last = next((s for s in signals if s["Timestamp_dt"] == work.index[-1]), None)
            signals = [s for s in signals if s["Timestamp_dt"] != work.index[-1]]
            signals.append(scanner_engine.merge_live(last, extra))
    for s in signals:
        rows.append({
            "Ticker": ticker, "Timeframe": timeframe,
            "Timestamp": s["Timestamp_dt"].strftime(
                "%Y-%m-%d" if str(timeframe).lower() in ("1d", "1w", "1wk", "1mo") else "%Y-%m-%d %H:%M:%S %Z"
            ),
            "Pattern": s["Pattern"], "Close": s["Close"],
            "ConsolidationHigh": s["ConsolidationHigh"], "ConsolidationLow": s["ConsolidationLow"],
            "ConsolRangePct": s["ConsolRangePct"], "StopLoss": s["StopLoss"],
            "Target1R": s["Target1R"], "Target2R": s["Target2R"], "RiskPct": s["RiskPct"],
            "StructPos": s["StructPos"], "Source": source_label,
            "Direction": s["Direction"], "TechnicalScore": s["TechnicalScore"], "Grade": s["Grade"],
            "PremiumTier": s.get("PremiumTier", 0), "PriceActionScore": s.get("PriceActionScore", np.nan),
            "MomentumSpike": s.get("MomentumSpike", 0), "MomentumSpikeBonus": s.get("MomentumSpikeBonus", 0.0),
            "EntryPattern": s.get("EntryPattern", ""), "StructureScore": s.get("StructureScore", np.nan),
            "TierChecks": s.get("TierChecks", ""),
            "PriorRedRun": s.get("PriorRedRun", 0), "RedLegScore": s.get("RedLegScore", np.nan),
            "RedLegPct": s.get("RedLegPct", np.nan), "RecapturePct": s.get("RecapturePct", np.nan),
            "VolVsRunBars": s.get("VolVsRunBars", np.nan),
            **{k: s.get(k, np.nan) for k in scanner_engine.ACCELERATION_FIELDS},
        })
    return pd.DataFrame(rows, columns=SIGNAL_COLUMNS)


def scan_timeframe_candles(
    ohlcv_by_ticker: Dict[str, pd.DataFrame],
    timeframe: str,
    config: ScannerConfig,
    latest_only: Optional[bool] = None,
    now_ist: Optional[datetime] = None,
) -> pd.DataFrame:
    use_latest = config.latest_only if latest_only is None else latest_only
    now_ist = now_ist or datetime.now(IST)
    frames: List[pd.DataFrame] = []

    for ticker, df in ohlcv_by_ticker.items():
        if df is None or df.empty:
            continue

        if timeframe in {"5m", "30m"} and use_latest:
            if timeframe == "5m":
                # Freeze at actual scheduled cutoff; avoid promoting a forming 5m bar.
                df = scanner_engine.completed_bars(df, timeframe, now_ist)
                if df.empty:
                    continue
            live_bar = _prepare_live_intraday_bars(
                df,
                now_ist=now_ist,
                include_fallback=config.include_intraday_fallback,
            )
            if live_bar.empty:
                continue
            sig_df = _compute_pattern_signals(
                ticker=ticker,
                timeframe=timeframe,
                df=df,
                config=config,
                candidate_indices=live_bar.index,
                source_label="live_intraday",
                live_cutoff=now_ist,
            )
        elif use_latest:
            cand_idx = df.index[-config.recent_bars_fallback :]
            sig_df = _compute_pattern_signals(
                ticker=ticker,
                timeframe=timeframe,
                df=df,
                config=config,
                candidate_indices=cand_idx,
                source_label="latest_bar",
            )
        else:
            sig_df = _compute_pattern_signals(
                ticker=ticker,
                timeframe=timeframe,
                df=df,
                config=config,
                candidate_indices=None,
                source_label="historical_scan",
            )

        if not sig_df.empty:
            frames.append(sig_df)

    combined = _safe_concat(frames, SIGNAL_COLUMNS)
    return scanner_engine.rank_scan(combined) if use_latest and not combined.empty else combined


def attach_historical_scanner(
    tabs: Dict[str, pd.DataFrame],
    historical_scanner: Optional[Callable[[], pd.DataFrame]] = None,
    historical_df: Optional[pd.DataFrame] = None,
) -> Dict[str, pd.DataFrame]:
    hist = pd.DataFrame()
    if historical_scanner is not None:
        hist = historical_scanner()
    elif historical_df is not None:
        hist = historical_df.copy()

    if hist is None or hist.empty:
        tabs["historical"] = pd.DataFrame(columns=SIGNAL_COLUMNS)
        return tabs

    norm_hist = hist.copy()
    if "Source" not in norm_hist.columns:
        norm_hist["Source"] = "linked_historical_scanner"
    if "Timeframe" not in norm_hist.columns:
        norm_hist["Timeframe"] = "hist"

    for col in SIGNAL_COLUMNS:
        if col not in norm_hist.columns:
            norm_hist[col] = np.nan
    norm_hist = norm_hist[SIGNAL_COLUMNS]

    tabs["historical"] = norm_hist
    tabs["all"] = _safe_concat([tabs.get("all", pd.DataFrame()), norm_hist], SIGNAL_COLUMNS)
    return tabs


def run_single_timeframe_scan(
    timeframe: str,
    tickers: List[str],
    latest_only: bool = True,
    include_intraday_fallback: bool = True,
    batch_size: int = 40,
) -> pd.DataFrame:
    period_map = dict(ScannerConfig().timeframe_periods)
    period = period_map.get(timeframe, "1y")
    cfg = ScannerConfig(
        tickers=list(tickers),
        timeframe_periods={timeframe: period},
        batch_size=batch_size,
        latest_only=latest_only,
        include_intraday_fallback=include_intraday_fallback,
    )
    started = time_module.perf_counter()
    ohlcv_map = _scan_batch_ohlcv(
        tickers=cfg.tickers,
        interval=timeframe,
        period=period,
        batch_size=cfg.batch_size,
    )
    data_elapsed = time_module.perf_counter() - started
    result = scan_timeframe_candles(
        ohlcv_by_ticker=ohlcv_map,
        timeframe=timeframe,
        config=cfg,
        latest_only=cfg.latest_only,
        now_ist=datetime.now(IST),
    )
    elapsed = time_module.perf_counter() - started
    logging.getLogger("imt.market_data").warning("Scan daily %s: data %.2fs, technical %.2fs, total %.2fs", timeframe, data_elapsed, elapsed-data_elapsed, elapsed)
    return result



def run_scheduled_daily_scan(timeframe, tickers, latest_only, include_fallback, cutoff):
    """Use original Daily Live detector, on verified completed NSE candles only."""
    tickers = tuple(tickers)
    cfg = ScannerConfig(tickers=list(tickers), latest_only=latest_only,
                        include_intraday_fallback=include_fallback)
    expected = scanner_engine.expected_completed_end(timeframe, cutoff)
    if timeframe == "1d" and expected is not None:
        frames = _scan_batch_ohlcv(list(tickers), "1d", cfg.timeframe_periods["1d"],
                                   completed_only=True, cutoff=cutoff,
                                   cache_namespace="daily_live_final_close_v6")
    else:
        frames = _fetch_paid_timeframe(list(tickers), timeframe, completed_as_of=cutoff,
                                       recovery_limit=3)
    good = {}
    for ticker in tickers:
        bars = frames.get(ticker)
        if bars is None or bars.empty:
            continue
        verified = _verified_completed_history(bars, timeframe, cutoff, expected)
        if verified is not None and len(verified) >= scanner_engine.MIN_BARS:
            good[ticker] = verified
    result = scan_timeframe_candles(good, timeframe, cfg, latest_only=latest_only,
                                    now_ist=pd.Timestamp(cutoff).to_pydatetime())
    missing = [ticker for ticker in tickers if ticker not in good]
    logging.getLogger('imt.market_data').warning(
        'DAILY LIVE COVERAGE %s verified=%d/%d expected=%s', timeframe, len(good), len(tickers), expected)
    result.attrs.update(imt_universe_size=len(tickers), imt_missing_or_stale=missing,
                        imt_full_fresh_universe=not missing)
    return result

def run_scanner(
    config: Optional[ScannerConfig] = None,
    uploaded_ref_df: Optional[pd.DataFrame] = None,
    historical_scanner: Optional[Callable[[], pd.DataFrame]] = None,
    historical_df: Optional[pd.DataFrame] = None,
) -> Dict[str, pd.DataFrame]:
    cfg = config or ScannerConfig()
    now_ist = datetime.now(IST)
    tabs: Dict[str, pd.DataFrame] = {}

    for tf, period in cfg.timeframe_periods.items():
        ohlcv_map = _scan_batch_ohlcv(
            tickers=cfg.tickers,
            interval=tf,
            period=period,
            batch_size=cfg.batch_size,
        )
        tabs[tf] = scan_timeframe_candles(
            ohlcv_by_ticker=ohlcv_map,
            timeframe=tf,
            config=cfg,
            latest_only=cfg.latest_only,
            now_ist=now_ist,
        )

    if uploaded_ref_df is not None and not uploaded_ref_df.empty:
        ref_copy = uploaded_ref_df.copy()
        if "Source" not in ref_copy.columns:
            ref_copy["Source"] = "uploaded_ref"
        for col in SIGNAL_COLUMNS:
            if col not in ref_copy.columns:
                ref_copy[col] = np.nan
        tabs["uploaded_ref"] = ref_copy[SIGNAL_COLUMNS]
    else:
        tabs["uploaded_ref"] = pd.DataFrame(columns=SIGNAL_COLUMNS)

    tabs["all"] = _safe_concat([tabs[tf] for tf in cfg.timeframe_periods], SIGNAL_COLUMNS)

    return attach_historical_scanner(
        tabs=tabs,
        historical_scanner=historical_scanner,
        historical_df=historical_df,
    )


@st.cache_data(ttl=30, max_entries=8, show_spinner=False)
def _cached_single_tf_scan(
    timeframe: str,
    tickers_tuple: tuple,
    latest_only: bool,
    include_fallback: bool,
) -> pd.DataFrame:
    with scanner_engine.SCAN_LOCK:
        return run_single_timeframe_scan(
            timeframe=timeframe, tickers=list(tickers_tuple),
            latest_only=latest_only, include_intraday_fallback=include_fallback,
        )


@st.cache_data(ttl=30, max_entries=12, show_spinner=False)
def fetch_realtime_stock_chart_data(ticker: str, interval: str = "5m", period: str = "5d") -> pd.DataFrame:
    if interval not in PAID_FNO_TIMEFRAMES:
        angel_df = angel_data.fetch_ohlcv(ticker, interval, period, normalizer=_normalize_single_ohlcv)
        if angel_df is not None and not angel_df.empty:
            return angel_df
    try:
        if interval in PAID_FNO_TIMEFRAMES:
            mapped = _fetch_paid_timeframe([ticker], interval)
            return mapped.get(ticker, pd.DataFrame(columns=["Open", "High", "Low", "Close", "Volume"]))
        with scanner_engine.YAHOO_LOCK:
            raw = yf.download(tickers=ticker, period=period, interval=interval,
                              auto_adjust=False, progress=False, threads=False, timeout=12)
        return _normalize_single_ohlcv(raw)
    except Exception as exc:
        logging.getLogger("imt.market_data").warning("Chart data request failed for %s (%s, %s): %s", ticker, interval, period, exc)
        return pd.DataFrame(columns=["Open", "High", "Low", "Close", "Volume"])


def _plot_tick_chart(ticker, ticks_df, stop_loss, target_1r, target_2r) -> None:
    """Tick-by-tick line: one point per live price update (not candles)."""
    fig = make_subplots(rows=1, cols=1)
    up = float(ticks_df["Price"].iloc[-1]) >= float(ticks_df["Price"].iloc[0])
    fig.add_trace(
        go.Scatter(
            x=ticks_df.index, y=ticks_df["Price"], mode="lines+markers", name=f"{ticker} ticks",
            line=dict(color="#059669" if up else "#dc2626", width=1.5, shape="linear"),
            marker=dict(size=4),
        ),
        row=1, col=1,
    )
    for lvl, dash, color, label, pos in (
        (stop_loss, "dash", "#dc2626", "SL", "top left"),
        (target_1r, "dot", "#2563eb", "1R", "top left"),
        (target_2r, "dashdot", "#059669", "2R", "bottom left"),
    ):
        if lvl is not None and np.isfinite(lvl):
            fig.add_hline(y=float(lvl), line_dash=dash, line_color=color,
                          annotation_text=f"{label} ₹{float(lvl):,.2f}", annotation_position=pos, row=1, col=1)
    fig.update_layout(
        title=f"Live Tick Chart — {ticker} ({len(ticks_df)} ticks)", height=500, template="plotly_dark" if st.session_state.get("imt_dark", False) else "plotly_white",
        hovermode="x unified", margin=dict(l=12, r=12, t=50, b=12), uirevision=f"tick_{ticker}",
    )
    fig.update_yaxes(title_text="Price (₹)", row=1, col=1)
    st.plotly_chart(fig, theme=None, width='stretch')


def _render_chart_body(
    ticker: str,
    interval: str = "5m",
    period: str = "5d",
    stop_loss: Optional[float] = None,
    target_1r: Optional[float] = None,
    target_2r: Optional[float] = None,
    live_view: str = "off",
    tick_minutes: int = 15,
) -> None:
    df = fetch_realtime_stock_chart_data(ticker=ticker, interval=interval, period=period)
    if df.empty:
        st.warning(f"No real-time OHLC bars returned for {ticker} ({interval}).")
        return

    live = live_view in ("candles", "ticks")
    quote = {}
    ticks_df = None
    if live:
        try:
            quote = live_feed.get_quote(ticker) or {}
            if live_view == "candles":
                df = live_feed.overlay_live_tick(df, interval, ticker)
            elif live_view == "ticks":
                ticks_df = live_feed.tick_frame(ticker, tick_minutes)
            st.caption(live_feed.status_line(ticker, quote=quote))
        except Exception as exc:  # never let the live feed break the page
            st.warning(f"Live feed unavailable ({type(exc).__name__}: {exc}). Showing the last chart instead.")
            live, quote, ticks_df, live_view = False, {}, None, "off"

    latest_close = float(df["Close"].iloc[-1])
    prev_close = float(df["Close"].iloc[-2]) if len(df) > 1 else latest_close
    if live and quote.get("ltp") and 0.5 * latest_close <= quote["ltp"] <= 2.0 * latest_close:
        latest_close = float(quote["ltp"])
        prev_close = float(quote.get("prev_close") or prev_close)   # day change vs previous close
    pct_change = ((latest_close - prev_close) / prev_close * 100.0) if prev_close else 0.0
    bar_stamp = pd.Timestamp(df.index[-1])
    if bar_stamp.tzinfo is None:
        bar_stamp = bar_stamp.tz_localize(IST)
    else:
        bar_stamp = bar_stamp.tz_convert(IST)
    last_bar_time = bar_stamp.strftime("%d %b %Y, %H:%M:%S IST")
    if str(interval).lower() in ("1d", "5d", "1w", "1wk", "1mo", "3mo"):
        last_bar_time = bar_stamp.strftime("%d %b %Y") + " (daily bar)"   # daily bars have no time of day
    if live:
        try:
            last_bar_time = live_feed.format_tick_time(quote)
        except Exception:
            pass

    # Two-column metric layout remains readable on narrow mobile screens.
    m1, m2 = st.columns(2)
    m1.metric("Stock", ticker)
    m2.metric(("Last Traded (live)" if live_feed.is_market_open() and live_feed._shown_ts(quote) is not None and 0 <= pd.Timestamp.now(tz=IST).timestamp() - live_feed._shown_ts(quote) <= 20 else "Last Available Price") if live else "Last Traded / Bar Close", f"₹{latest_close:,.2f}", f"{pct_change:+.2f}%")
    m3, m4 = st.columns(2)
    m3.metric("Chart Interval", interval)
    m4.metric("Lookback Window", period)
    st.markdown("**Last Tick Time (IST)**" if live else "**Latest Bar Timestamp (IST)**")
    st.code(last_bar_time, language=None)

    if live_view == "ticks":
        if ticks_df is not None and len(ticks_df) >= 2:
            _plot_tick_chart(ticker, ticks_df, stop_loss, target_1r, target_2r)
            return
        st.info("Waiting for live ticks. Outside 09:15 to 15:30 IST (Mon to Fri) there are no new trades; "
                "the last candle chart is shown below.")

    fig = make_subplots(
        rows=2,
        cols=1,
        shared_xaxes=True,
        vertical_spacing=0.05,
        row_heights=[0.74, 0.26],
    )

    fig.add_trace(
        go.Candlestick(
            x=df.index,
            open=df["Open"],
            high=df["High"],
            low=df["Low"],
            close=df["Close"],
            name=f"{ticker} ({interval})",
            increasing_line_color="#059669",
            increasing_fillcolor="#10b981",
            decreasing_line_color="#dc2626",
            decreasing_fillcolor="#ef4444",
        ),
        row=1,
        col=1,
    )

    vol_colors = [
        "#10b981" if float(c) >= float(o) else "#ef4444"
        for o, c in zip(df["Open"], df["Close"])
    ]
    fig.add_trace(
        go.Bar(
            x=df.index,
            y=df["Volume"],
            name="Volume",
            marker_color=vol_colors,
            opacity=0.65,
        ),
        row=2,
        col=1,
    )

    if stop_loss is not None and np.isfinite(stop_loss):
        fig.add_hline(
            y=float(stop_loss),
            line_dash="dash",
            line_color="#dc2626",
            annotation_text=f"SL ₹{float(stop_loss):,.2f}",
            annotation_position="top left",
            row=1,
            col=1,
        )
    if target_1r is not None and np.isfinite(target_1r):
        fig.add_hline(
            y=float(target_1r),
            line_dash="dot",
            line_color="#2563eb",
            annotation_text=f"1R ₹{float(target_1r):,.2f}",
            annotation_position="top left",
            row=1,
            col=1,
        )
    if target_2r is not None and np.isfinite(target_2r):
        fig.add_hline(
            y=float(target_2r),
            line_dash="dashdot",
            line_color="#059669",
            annotation_text=f"2R ₹{float(target_2r):,.2f}",
            annotation_position="bottom left",
            row=1,
            col=1,
        )

    fig.update_layout(
        title=f"{'Live' if live_view == 'candles' else 'Latest Available'} Chart — {ticker} ({interval})",
        height=500,
        xaxis_rangeslider_visible=False,
        template="plotly_dark" if st.session_state.get("imt_dark", False) else "plotly_white",
        hovermode="x unified",
        margin=dict(l=12, r=12, t=50, b=12),
        showlegend=False,
        uirevision=f"candles_{ticker}_{interval}",
    )
    _iv = str(interval).lower()
    if _iv in ("1m", "2m", "5m", "10m", "15m", "30m", "60m", "1h", "90m"):
        # hide weekends and the 15:30 to 09:15 overnight gap so candles sit side by side
        fig.update_xaxes(rangebreaks=[dict(bounds=["sat", "mon"]),
                                      dict(bounds=[15.5, 9.25], pattern="hour")])
    elif _iv == "1d":
        fig.update_xaxes(rangebreaks=[dict(bounds=["sat", "mon"])])
    fig.update_yaxes(title_text="Price (₹)", row=1, col=1)
    fig.update_yaxes(title_text="Volume", row=2, col=1)

    st.plotly_chart(fig, theme=None, width='stretch')


def _render_scheduled_chart(ticker, interval, period, stop_loss, target_1r, target_2r,
                            view, tick_minutes, refresh_s, module_key=None):
    @st.fragment(run_every=refresh_s)
    def chart_body():
        if module_key and not _verified_live_research(module_key):
            st.rerun()
        _render_chart_body(ticker, interval, period, stop_loss, target_1r, target_2r, view, tick_minutes)
    chart_body()


def _live_chart_panel(
    ticker: str,
    interval: str,
    period: str,
    stop_loss: Optional[float],
    target_1r: Optional[float],
    target_2r: Optional[float],
    key_prefix: str,
    key: str,
    module_key=None,
) -> None:
    """Toggle + controls + chart in ONE fragment.

    Flipping the toggle or changing a live control re-runs only this panel, not the whole page,
    so it responds at once (the old version re-ran the entire app on every tap). While live mode
    is ON the panel refreshes itself every few seconds; when OFF it does nothing.
    """
    pref_key = f"live_pref_{key_prefix}"     # survives widget-state resets and ticker changes
    toggle_key = f"live_on_{key}"

    def _remember_live() -> None:
        st.session_state[pref_key] = bool(st.session_state.get(toggle_key, False))

    live_on = st.toggle(
        "🔴 Live real-time price (tick-by-tick)",
        value=bool(st.session_state.get(pref_key, False)),
        key=toggle_key,
        on_change=_remember_live,
    )
    if not live_on:
        _render_chart_body(ticker, interval, period, stop_loss, target_1r, target_2r, "off", 15)
        return

    c1, c2, c3 = st.columns(3)
    view_label = c1.radio("Live view", ["Candles + live tick", "Tick-by-tick line"], key=f"live_view_{key}")
    tick_minutes = c2.selectbox("Tick window (minutes)", [5, 15, 30, 60, 375], index=1, key=f"live_win_{key}",
                                help="375 = the whole trading session")
    refresh_s = c3.selectbox("Refresh every (seconds)", [1, 2, 5], index=1, key=f"live_rf_{key}")
    try:
        live_feed.subscribe([ticker])
    except Exception as exc:
        st.warning(f"Could not start the live feed ({type(exc).__name__}: {exc}).")
    view = "candles" if view_label.startswith("Candles") else "ticks"
    _render_scheduled_chart(ticker, interval, period, stop_loss, target_1r, target_2r,
                            view, int(tick_minutes), float(refresh_s), module_key=module_key)


def render_realtime_stock_chart(
    ticker: str,
    interval: str = "5m",
    period: str = "5d",
    stop_loss: Optional[float] = None,
    target_1r: Optional[float] = None,
    target_2r: Optional[float] = None,
    key_prefix: str = "chart",
    module_key=None,
) -> None:
    """Chart with an optional LIVE mode: updates every 1-5 s without a page refresh."""
    key = re.sub(r"\W+", "_", f"{key_prefix}_{ticker}_{interval}_{period}")
    if module_key and not _verified_live_research(module_key):
        return
    _live_chart_panel(ticker, interval, period, None, None, None, key_prefix, key, module_key=module_key)


def _clean_text(raw_text: str) -> str:
    return re.sub(r"\s+", " ", (raw_text or "")).strip()


def _parse_rss_items(xml_text: str, source_name: str, limit: int = 20) -> List[dict]:
    items: List[dict] = []
    if not xml_text:
        return items
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return items

    channel_items = root.findall(".//item")
    if not channel_items:
        channel_items = root.findall(".//{http://www.w3.org/2005/Atom}entry")

    for entry in channel_items[:limit]:
        title_el = entry.find("title")
        if title_el is None:
            title_el = entry.find("{http://www.w3.org/2005/Atom}title")
        title = _clean_text(title_el.text or "") if title_el is not None else ""

        link = ""
        link_el = entry.find("link")
        if link_el is not None:
            link = _clean_text(link_el.text or link_el.attrib.get("href") or "")
        if not link:
            atom_link = entry.find("{http://www.w3.org/2005/Atom}link")
            if atom_link is not None:
                link = _clean_text(atom_link.attrib.get("href") or "")

        pub_el = entry.find("pubDate")
        if pub_el is None:
            pub_el = entry.find("{http://www.w3.org/2005/Atom}updated")
        pub_raw = _clean_text(pub_el.text or "") if pub_el is not None else ""
        published_str = pub_raw
        sort_ts = 0.0
        if pub_raw:
            try:
                dt_obj = parsedate_to_datetime(pub_raw)
                if dt_obj.tzinfo is None:
                    dt_obj = dt_obj.replace(tzinfo=IST)
                else:
                    dt_obj = dt_obj.astimezone(IST)
                published_str = dt_obj.strftime("%d %b %Y, %I:%M %p IST")
                sort_ts = dt_obj.timestamp()
            except Exception:
                pass

        if title:
            items.append(
                {
                    "Source": source_name,
                    "Headline": title,
                    "Published": published_str,
                    "Link": link,
                    "_ts": sort_ts,
                }
            )
    return items


@st.cache_data(ttl=300, max_entries=8, show_spinner=False)
def fetch_open_financial_news(watchlist_tickers: Tuple[str, ...] = ()) -> pd.DataFrame:
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        "Accept": "application/rss+xml, application/xml, text/xml, */*",
    }
    rows: List[dict] = []

    from concurrent.futures import ThreadPoolExecutor
    jobs = [(name, url, 18) for name, url in OPEN_RSS_FEEDS]
    for label, query in [("Market News (Open)", "Indian stock market NSE Nifty Sensex"),
                         ("Business & Economy", "RBI SEBI corporate earnings India")]:
        jobs.append((label, f"https://news.google.com/rss/search?q={quote_plus(query)}&hl=en-IN&gl=IN&ceid=IN:en", 15))

    def fetch_feed(job):
        label, url, limit = job
        try:
            resp = requests.get(url, headers=headers, timeout=8)
            if resp.ok and resp.text:
                return _parse_rss_items(resp.text, label, limit=limit)
        except Exception:
            pass
        return []

    with ThreadPoolExecutor(max_workers=4) as pool:
        for items in pool.map(fetch_feed, jobs):
            rows.extend(items)

    yf_logger = logging.getLogger("yfinance")
    prev = yf_logger.level
    yf_logger.setLevel(logging.CRITICAL)
    try:
        for tkr in list(watchlist_tickers)[:8]:
            try:
                news_list = yf.Ticker(tkr).news or []
                for n in news_list[:4]:
                    content = n.get("content", n) if isinstance(n, dict) else {}
                    headline = _clean_text(content.get("title") or n.get("title") or "")
                    url = _clean_text(
                        (content.get("canonicalUrl") or {}).get("url")
                        or (content.get("clickThroughUrl") or {}).get("url")
                        or n.get("link")
                        or ""
                    )
                    pub_date = _clean_text(content.get("pubDate") or "")
                    if headline:
                        rows.append(
                            {
                                "Source": f"Yahoo Finance ({tkr.replace('.NS', '')})",
                                "Headline": headline,
                                "Published": pub_date or "Latest",
                                "Link": url,
                                "_ts": 0.0,
                            }
                        )
            except Exception:
                continue
    finally:
        yf_logger.setLevel(prev)

    if not rows:
        return pd.DataFrame(columns=["Source", "Headline", "Published", "Link"])

    df_news = pd.DataFrame(rows).drop_duplicates(subset=["Headline"]).reset_index(drop=True)
    df_news = df_news.sort_values(by=["_ts"], ascending=False).drop(columns=["_ts"]).reset_index(drop=True)
    return df_news


def render_latest_financial_news_tab(watchlist_tickers: Optional[List[str]] = None, sources: Optional[List[str]] = None) -> None:
    st.markdown("### Latest Financial News")
    st.caption(
        "Financial news RSS feeds (Moneycontrol, Business Standard, Mint, etc)."
    )

    c_btn, c_src, c_q = st.columns([1.2, 1.5, 2.3])
    with c_btn:
        if st.button("Refresh News", type="primary", key="news_refresh_btn"):
            fetch_open_financial_news.clear()

    tickers_tuple = tuple(watchlist_tickers or DEFAULT_FNO_TICKERS[:8])
    with st.spinner("Fetching latest financial headlines..."):
        news_df = fetch_open_financial_news(tickers_tuple)

    if news_df.empty:
        st.info("No headlines could be retrieved right now. Click **Refresh News** to retry.")
        return

    if sources:
        # General public feeds remain visible; provider-specific options filter their own headlines.
        all_providers = {"Moneycontrol", "Business Standard", "Mint", "Yahoo Finance"}
        if set(sources) != all_providers:
            prefixes = tuple(sources)
            news_df = news_df[news_df["Source"].str.startswith(prefixes, na=False)]
    with c_src:
        source_options = ["All Sources"] + sorted(news_df["Source"].unique().tolist())
        if st.session_state.get("news_source_filter") not in source_options:
            st.session_state["news_source_filter"] = "All Sources"
        selected_source = st.selectbox("Source", source_options, key="news_source_filter")

    with c_q:
        search_query = st.text_input(
            "Filter by stock / keyword",
            value="",
            placeholder="e.g. RELIANCE, Nifty, RBI, Bank...",
            key="news_search_input",
        ).strip().lower()

    filtered = news_df.copy()
    if selected_source != "All Sources":
        filtered = filtered[filtered["Source"] == selected_source]
    if search_query:
        filtered = filtered[
            filtered["Headline"].str.lower().str.contains(search_query, na=False)
            | filtered["Source"].str.lower().str.contains(search_query, na=False)
        ]

    st.caption(f"Showing **{len(filtered)}** headlines")

    dark = st.session_state.get("imt_dark", False)
    link_color, ink, muted, border, badge_bg = (
        ("#93c5fd", "#e6edf7", "#b6c5d8", "#29384d", "#20334b") if dark else
        ("#174ea6", "#14243a", "#52647a", "#dbe3ec", "#e5edf7")
    )
    news_cards = []
    for _, item in filtered.head(45).iterrows():
        source = html.escape(str(item["Source"]))
        published = html.escape(str(item.get("Published") or ""))
        headline = html.escape(str(item["Headline"]))
        url = str(item.get("Link") or "").strip()
        if url.lower().startswith(("https://", "http://")):
            safe_url = html.escape(url, quote=True)
            title = (f'<a href="{safe_url}" target="_blank" rel="noopener noreferrer" '
                     f'style="color:{link_color} !important;text-decoration:underline;">'
                     f'<span style="color:{link_color} !important;">{headline}</span></a>')
        else:
            title = f'<span style="color:{ink};">{headline}</span>'
        news_cards.append(
            f'<div style="padding:8px 0 12px;border-bottom:1px solid {border};overflow-wrap:anywhere;">'
            f'<div style="color:{muted};font-size:13px;margin-bottom:6px;">'
            f'<span style="background:{badge_bg};color:{ink};padding:2px 7px;border-radius:5px;">{source}</span>'
            f' &nbsp;{published}</div>'
            f'<div style="font-size:16px;font-weight:600;line-height:1.5;">{title}</div></div>'
        )
    if news_cards:
        st.markdown("".join(news_cards), unsafe_allow_html=True)



def _scan_candle_label(value):
    if not value:
        return ""
    try:
        stamp = pd.Timestamp(value)
        if stamp.tzinfo is not None:
            stamp = stamp.tz_convert(IST)
        return stamp.strftime("%d %b %Y, %H:%M IST")
    except (ValueError, TypeError, OverflowError):
        return str(value)


def _prepared_scan_state(view):
    """Short, honest labels for the saved candle, not the browser clock."""
    candle = _scan_candle_label(view.get("boundary"))
    if view.get("frame") is None:
        return "Checking saved results…" if view.get("restoring") else "Preparing results automatically…"
    if view.get("state") == "updating":
        return f"Saved results: {candle} · updating" if candle else "Updating saved results…"
    return f"Candle: {candle}" if candle else "Results available"


def _coverage_notice(frame, label=""):
    missing = len(frame.attrs.get("imt_missing_or_stale", []))
    if not missing:
        return ""
    total = frame.attrs.get("imt_universe_size", 0)
    coverage = f"{total - missing}/{total} symbols" if total >= missing else f"{missing} symbols unavailable"
    return f"{label}: {coverage}" if label else f"Partial data · {coverage}"


def render_daily_scanner_tab() -> None:
    if _verified_private_admin():
        _private_render_daily_scanner_tab()
        return
    st.markdown("### Market Data Scanner")
    render_objective_analytics("market_data", DEFAULT_FNO_TICKERS)



# =========================================================
# SUBSCRIPTION GATE & PAID TABS
# =========================================================

def _ensure_subscription_state() -> None:
    if "paid_subscriptions" not in st.session_state:
        st.session_state["paid_subscriptions"] = {
            "fno_index": {"active": False, "plan": None},
            "swing": {"active": False, "plan": None},
            "investment": {"active": False, "plan": None},
        }





@st.cache_data(ttl=120, max_entries=4, show_spinner=False)
def _fetch_plan_catalogue() -> dict:
    """Read plan prices (in paise) from the payment API so checkout shows the real price."""
    try:
        rr = requests.get(f"{PAYMENT_API_BASE_URL}/plans", timeout=10)
        if rr.ok:
            return rr.json() or {}
    except requests.RequestException:
        pass
    return {}


def _annual_plan_caption(module_key: str, catalogue: dict) -> str:
    plan_id = {"fno_index": "fno_annual", "swing": "swing_annual", "investment": "investment_annual"}.get(module_key)
    plan = catalogue.get(plan_id) or {}
    try:
        amount = int(plan["amount"])
        days = int(plan["duration_days"])
        if amount <= 0 or days <= 0:
            raise ValueError("Invalid annual plan")
    except (KeyError, ValueError, TypeError):
        return "Annual plan price is temporarily unavailable. Please refresh before subscribing."
    return f"Annual plan after the first 30 days: ₹{amount / 100:,.2f} / {days} days. Optional purchase; no automatic renewal."


def _subscription_card_html(plan_name: str, price_label: str, billing_note: str,
                            tag_html: str = "", *, introductory: bool = False,
                            annual_note: str = "", future_plan: bool = False) -> str:
    # Single continuous HTML block: no markdown indentation/code-block leakage.
    border = "#10b981" if introductory else "#dbe3ed"
    background = "linear-gradient(145deg,#ecfdf5,#ffffff 68%)" if introductory else "#f8fafc"
    top = ('<div style="font-size:.7rem;letter-spacing:.09em;font-weight:800;color:#047857;margin-bottom:9px;">NEW SUBSCRIBER OFFER</div>' if introductory else '')
    availability = ('<div style="margin-top:12px;color:#475569;font-size:.78rem;font-weight:650;">Available after your introductory access expires</div>' if future_plan else '')
    annual = (f'<div style="margin-top:14px;padding:11px 12px;border-radius:10px;background:#e8eef5;color:#1e293b;font-size:.82rem;line-height:1.55;"><strong>Annual pricing</strong><div>{html.escape(annual_note)}</div></div>' if annual_note else '')
    return (
        f'<div style="border:1px solid {border};border-top:4px solid {border};border-radius:17px;'
        f'padding:1.15rem;background:{background};margin-bottom:.65rem;min-height:126px;'
        'box-shadow:0 6px 18px rgba(15,23,42,.07);overflow-wrap:anywhere;">'
        f'{top}<div style="font-weight:800;color:#0f172a;font-size:1.05rem;line-height:1.35;">{html.escape(plan_name)}</div>'
        f'{tag_html}'
        f'<div style="font-weight:850;font-size:{"2.35rem" if introductory else "1.6rem"};color:#047857;margin:.4rem 0;line-height:1.2;">{html.escape(price_label)}</div>'
        f'<div style="font-size:.86rem;color:#334155;line-height:1.55;">{html.escape(billing_note)}</div>'
        f'{annual}{availability}</div>'
    )


def _intro_discount_html(paise: int, days: int, *, comparable: bool) -> str:
    # Compare only equivalent 30-day plans. Investment has no regular monthly plan.
    label = "INTRODUCTORY DISCOUNT"
    savings = ""
    if comparable and days == 30 and paise > 9900:
        discount = (paise - 9900) * 100 // paise
        label = f"{discount}% OFF"
        savings = (f'<div style="margin-top:9px;font-size:.85rem;color:#475569;">'
                   f'<span style="text-decoration:line-through;">₹{paise / 100:,.2f}</span>'
                   f' <strong style="color:#047857;">Save ₹{(paise - 9900) / 100:,.2f}</strong></div>')
    return ('<div style="display:flex;flex-wrap:wrap;gap:6px;margin-top:11px;">'
            f'<span style="background:#fde68a;color:#78350f;padding:5px 10px;border-radius:7px;font-size:.75rem;font-weight:850;">{label}</span>'
            '<span style="background:#d1fae5;color:#065f46;padding:5px 10px;border-radius:7px;font-size:.75rem;font-weight:800;">FIRST 30 DAYS ONLY</span></div>' + savings)


def _lookup_plan(plan_id: str, checkout: dict) -> dict:
    plan = dict(_fetch_plan_catalogue().get(plan_id) or {})
    plan["name"] = str(plan.get("name") or checkout.get("plan_name") or plan_id)
    return plan


def _open_checkout(plan_id: str, plan_name: str, price_label: str, introductory: bool = False) -> None:
    """'Subscribe Now' opens the in-app order-summary page (same flow as the education site)."""
    st.session_state["imt_checkout"] = {
        "plan_id": plan_id, "plan_name": plan_name, "price_label": price_label, "introductory": introductory,
    }


def render_checkout_page(checkout: dict, id_token) -> None:
    """Order-summary page. Razorpay opens from this site, the approved origin."""
    if not NEW_ANALYTICS_SUBSCRIPTIONS_ENABLED:
        st.info("New subscriptions are temporarily paused pending service and regulatory review.")
        if st.button("Back to Home Page", key="imt_checkout_review_return"):
            st.session_state.pop("imt_checkout", None)
            st.rerun()
        return

    plan_id = checkout.get("plan_id")
    plan = _lookup_plan(plan_id, checkout)
    amount_paise = plan.get("amount") or 0
    introductory = checkout.get("introductory") is True
    if not id_token:
        st.warning("Please sign in to continue to checkout.")
        if st.button("← Back to Home Page", key="imt_checkout_return_nosignin"):
            st.session_state.pop("imt_checkout", None)
            st.rerun()
        return
    if introductory:
        # Revalidate eligibility against the authenticated API, never a cached public price.
        try:
            rr = requests.get(f"{PAYMENT_API_BASE_URL}/subscription-status", headers={"Authorization": f"Bearer {id_token}"}, timeout=15)
            rr.raise_for_status()
            module_key = {"fno_monthly":"fno_index", "swing_monthly":"swing", "investment_intro":"investment"}.get(plan_id)
            eligible = ((rr.json().get("subscriptions") or {}).get(module_key) or {}).get("intro_eligible") is True
        except (requests.RequestException, ValueError, TypeError, AttributeError):
            eligible = False
        if not eligible:
            st.warning("The first-month offer could not be confirmed. Return to the module and refresh subscription access before paying.")
            if st.button("Back to Home Page", key="imt_intro_return"):
                st.session_state.pop("imt_checkout", None)
                st.session_state.pop("imt_role_cache", None)
                st.rerun()
            return
        offer = plan.get("intro_offer") or {}
        if offer.get("module") != module_key or offer.get("amount") != 9900 or offer.get("duration_days") != 30:
            st.warning("The ₹99 offer could not be verified against the payment catalogue. Refresh and reopen checkout before paying.")
            if st.button("Back to Home Page", key="imt_intro_catalogue_return"):
                _fetch_plan_catalogue.clear()
                st.session_state.pop("imt_checkout", None)
                st.rerun()
            return
        amount_paise = offer["amount"]
    try:
        amount_paise = int(amount_paise)
        if amount_paise <= 0 or int(plan.get("duration_days", 0)) <= 0:
            raise ValueError("Invalid plan")
    except (TypeError, ValueError):
        st.warning("The current plan price is unavailable. Return to the module and retry before paying.")
        if st.button("Back to Home Page", key="imt_checkout_missing_plan"):
            _fetch_plan_catalogue.clear()
            st.session_state.pop("imt_checkout", None)
            st.rerun()
        return
    amount_display = f"₹{amount_paise / 100:,.2f}"
    if introductory:
        st.markdown(_subscription_card_html(
            str(plan.get("name") or plan_id), "₹99",
            "30 days of analytics access. One-time payment; no automatic renewal.",
            _intro_discount_html(int(plan["amount"]), int(plan["duration_days"]), comparable=plan_id != "investment_intro"),
            introductory=True, annual_note=_annual_plan_caption(module_key, _fetch_plan_catalogue())), unsafe_allow_html=True)

    st.markdown(r"""
<style>
.block-container{padding-top:1.2rem !important;}
.ck-card{background:#fff;border:1px solid #e2e8f0;border-radius:22px;padding:26px 24px;
 box-shadow:0 16px 45px rgba(15,23,42,.07);max-width:640px;margin:0 auto 16px;}
.ck-eyebrow{font-size:12px;text-transform:uppercase;letter-spacing:1.4px;color:#0f8a70;font-weight:800;}
.ck-card h1{font-size:28px;line-height:1.15;letter-spacing:-1px;margin:10px 0;color:#122033;padding:0;}
.ck-card p{color:#64748b;line-height:1.65;margin:0;}
.ck-feat{display:flex;gap:12px;align-items:flex-start;color:#475569;font-size:14px;margin-top:15px;}
.ck-tick{width:24px;height:24px;flex:none;border-radius:50%;background:#e7f7f1;color:#047857;
 display:flex;align-items:center;justify-content:center;font-weight:800;}
</style>
<div class="imt-ck-start"></div>
<div class="ck-card">
 <div class="ck-eyebrow">Secure payment</div>
 <h1>Complete your subscription</h1>
 <p>You are one step away from accessing your market analytics modules. Payments are securely processed by Razorpay. Your access is enabled only after payment verification.</p>
 <div class="ck-feat"><span class="ck-tick">✓</span><span>Secure payment processing by Razorpay</span></div>
 <div class="ck-feat"><span class="ck-tick">✓</span><span>UPI, Net Banking, cards and other methods available when enabled on your Razorpay account</span></div>
 <div class="ck-feat"><span class="ck-tick">✓</span><span>Your subscription is activated after server-side payment verification</span></div>
</div>
""", unsafe_allow_html=True)

    # Always open the new page at the top.
    components.html(
        "<script>try{var d=window.parent.document;"
        "var m=d.querySelector('section.main')||d.querySelector('.stMain');"
        "if(m){m.scrollTo(0,0);}window.parent.scrollTo(0,0);}catch(e){}</script>",
        height=0)

    cfg = {
        "api_base": PAYMENT_API_BASE_URL,
        "plan_id": plan_id,
        "id_token": id_token,
        "plan_name": str(plan.get("name") or plan_id) + (" · First 30 days ₹99" if introductory else ""),
        "amount_display": amount_display,
        "expected_amount": amount_paise,
        "introductory": introductory,
    }
    cfg_json = json.dumps(cfg, ensure_ascii=False).replace("</", "<\\/")
    page = r"""<!doctype html>
<html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<style>
*{box-sizing:border-box}
body{margin:0;padding:2px;font-family:Inter,Arial,Helvetica,sans-serif;color:#122033;background:transparent}
.card{max-width:640px;margin:0 auto;background:#fff;border:1px solid #e2e8f0;border-radius:22px;padding:24px;box-shadow:0 16px 45px rgba(15,23,42,.07)}
h2{font-size:19px;margin:0 0 18px}
.plan{border:1px solid #e5eaf0;background:#f8fafc;border-radius:15px;padding:17px}
.lbl{font-size:13px;color:#64748b}.name{font-weight:750;margin-top:5px}
.price{font-size:32px;font-weight:850;letter-spacing:-.8px;color:#047857;margin-top:10px}
.price small{font-size:13px;font-weight:600;color:#64748b;letter-spacing:0}
.rule{height:1px;background:#edf1f5;margin:20px 0}
.total{display:flex;justify-content:space-between;font-weight:700}
.secure{font-size:13px;color:#718096;line-height:1.6;margin:16px 0}
button{width:100%;border:0;border-radius:13px;padding:16px 18px;font-size:16px;font-weight:800;cursor:pointer}
#pay{background:linear-gradient(135deg,#047857,#059669);color:#fff;box-shadow:0 8px 20px #05966933}
#check{margin-top:10px;background:#eef5f3;color:#047857;border:1px solid #d7e9e2;font-size:14px;padding:13px}
button:disabled{opacity:.6;cursor:wait}
.status{display:none;margin-top:14px;border-radius:12px;padding:13px 14px;font-size:13px;line-height:1.5}
.status.show{display:block}.info{background:#eff6ff;color:#1d4ed8}.error{background:#fff1f2;color:#be123c}.success{background:#ecfdf5;color:#047857}
</style></head><body>
<div class="card">
<h2>Order summary</h2>
<div class="plan"><div class="lbl">Selected plan</div><div class="name" id="pn"></div>
<div class="price"><span id="pr"></span> <small>INR</small></div></div>
<div class="rule"></div>
<div class="total"><span>Total payable</span><span id="tt"></span></div>
<p class="secure">🔒 Your payment details are handled by Razorpay. Do not close this page while payment confirmation is in progress.</p>
<button id="pay" type="button">Pay securely with Razorpay</button>
<button id="check" type="button">Check payment status</button>
<div id="status" class="status info" aria-live="polite"></div>
</div>
<script src="https://checkout.razorpay.com/v1/checkout.js"></script>
<script>
const cfg = __CFG__;
const pay=document.getElementById("pay"), check=document.getElementById("check"), box=document.getElementById("status");
document.getElementById("pn").textContent=cfg.plan_name;
document.getElementById("pr").textContent=cfg.amount_display;
document.getElementById("tt").textContent=cfg.amount_display;
let active=null, received=false, done=false;
function show(m,k){box.textContent=m;box.className="status show "+k;}
function confirmed(){
  done=true;show("Payment confirmed and your subscription has been activated. Use “Back to Home Page” below, then press “Refresh subscription access”.","success");
  pay.disabled=true;pay.textContent="Payment successful";check.style.display="none";
}
async function checkStatus(){
  if(!active||!active.status_url){show("No payment has been started yet.","info");return;}
  check.disabled=true;check.textContent="Checking…";
  try{
    const r=await fetch(active.status_url,{cache:"no-store"});
    const d=await r.json().catch(()=>({}));
    if(!r.ok)throw new Error(d.detail||("Status check failed (HTTP "+r.status+")"));
    if(d.status==="paid"){confirmed();return;}
    if(d.status==="expired"){show("This checkout has expired. Return to the home page and start again. If you already paid, do not pay again until support checks it.","error");return;}
    show("Payment is not confirmed yet. If you just paid, wait a few seconds and check again. Do not pay again while the status is pending.","info");
  }catch(e){show("Could not check payment status: "+e.message,"error");}
  finally{if(!done){check.disabled=false;check.textContent="Check payment status";}}
}
async function verify(res){
  received=true;pay.disabled=true;pay.textContent="Verifying payment…";
  show("Payment received. Verifying securely and activating your subscription…","info");
  try{
    const r=await fetch(active.verify_url,{method:"POST",headers:{"Content-Type":"application/json"},
      body:JSON.stringify({razorpay_order_id:res.razorpay_order_id,razorpay_payment_id:res.razorpay_payment_id,razorpay_signature:res.razorpay_signature})});
    const d=await r.json().catch(()=>({}));
    if(!r.ok)throw new Error(d.detail||("Verification failed (HTTP "+r.status+")"));
    confirmed();
  }catch(e){
    show("Payment may have been received, but confirmation is still pending. Do not pay again. Use “Check payment status” shortly. "+e.message,"error");
    pay.textContent="Verification pending";check.disabled=false;
  }
}
async function ensureOrder(){
  if(active)return active;
  const r=await fetch(cfg.api_base+"/create-order",{method:"POST",
    headers:{"Content-Type":"application/json","Authorization":"Bearer "+cfg.id_token},
    body:JSON.stringify({plan_id:cfg.plan_id,introductory:cfg.introductory,expected_amount:cfg.expected_amount})});
  const d=await r.json().catch(()=>({}));
  if(!r.ok)throw new Error(typeof d.detail==="string"?d.detail:"Could not create the order. Please try again.");
  const c=d.checkout;
  if(!c||!c.order_id||!c.key||!c.verify_url||!c.status_url)throw new Error("The payment API did not return the required checkout details.");
  if(Number(c.amount)!==Number(cfg.expected_amount))throw new Error("The plan price changed. Return to the home page and reopen checkout before paying.");
  active=c;return c;
}
pay.addEventListener("click",async function(){
  pay.disabled=true;pay.textContent="Preparing secure order…";show("Creating your order. Please wait.","info");
  try{
    const c=await ensureOrder();
    if(typeof Razorpay==="undefined")throw new Error("Razorpay Checkout could not load. Please reload and try again.");
    pay.textContent="Opening secure checkout…";
    const rz=new Razorpay({
      key:c.key,amount:c.amount,currency:c.currency,name:c.name,description:c.description,order_id:c.order_id,
      handler:verify,
      modal:{ondismiss:function(){
        if(!received){pay.disabled=false;pay.textContent="Pay securely with Razorpay";}
        show("Checkout closed. If you completed a payment, use “Check payment status” before trying again.","info");
      }},
      theme:{color:"#047857"},retry:{enabled:true},
      /* Show every payment method up-front (UPI, cards, net banking, wallets)
         instead of the single "PhonePe / More Options" shortcut screen. */
      config:{display:{
        blocks:{
          upi:{name:"Pay via UPI",instruments:[{method:"upi"}]},
          card:{name:"Cards",instruments:[{method:"card"}]},
          netbanking:{name:"Net Banking",instruments:[{method:"netbanking"}]},
          wallet:{name:"Wallets",instruments:[{method:"wallet"}]}
        },
        sequence:["block.upi","block.card","block.netbanking","block.wallet"],
        preferences:{show_default_blocks:false}
      }}
    });
    rz.on("payment.failed",function(ev){
      const e=ev&&ev.error?ev.error:{};
      received=false;pay.disabled=false;pay.textContent="Try payment again";
      show("Payment was not completed: "+(e.description||e.reason||"Please choose another payment method."),"error");
    });
    rz.open();
  }catch(e){
    show(e.message||"Unable to start checkout. Please try again.","error");
    pay.disabled=false;pay.textContent="Pay securely with Razorpay";
  }
});
check.addEventListener("click",checkStatus);
document.addEventListener("visibilitychange",function(){if(!document.hidden&&active&&!done){checkStatus();}});
</script></body></html>"""
    components.html(page.replace("__CFG__", cfg_json), height=640, scrolling=True)

    st.markdown("<div style='max-width:640px;margin:6px auto 0;text-align:center;color:#64748b;font-size:14px'>"
                "Done here, or changed your mind?</div>", unsafe_allow_html=True)
    if st.button("← Back to Home Page", key="imt_checkout_return", width="stretch"):
        st.session_state.pop("imt_role_cache", None)
        st.session_state.pop("imt_checkout", None)
        st.rerun()
    st.caption("Incredible Market Terminal · Secure checkout")


def _render_subscription_gate(
    module_key: str,
    title: str,
    subtitle: str,
    plans: List[Tuple[str, str, str]],
) -> bool:
    """Check module entitlement and provide a persistent hosted Razorpay checkout link."""
    st.markdown(f"### {title}")
    st.caption(subtitle)

    auth_data = st.session_state.get("imt_firebase_auth")
    if not auth_data:
        catalogue = _fetch_plan_catalogue()
        intro_id = {"fno_index": "fno_monthly", "swing": "swing_monthly", "investment": "investment_intro"}.get(module_key)
        configured = catalogue.get(intro_id) or {}
        offer = configured.get("intro_offer") or {}
        try:
            paise, days = int(configured.get("amount", 0)), int(configured.get("duration_days", 0))
        except (TypeError, ValueError):
            paise, days = 0, 0
        if offer.get("module") == module_key and offer.get("amount") == 9900 and offer.get("duration_days") == 30:
            st.markdown(_subscription_card_html(
                str(configured.get("name") or title), "₹99",
                "30 days of analytics access. One offer per eligible account per module. No automatic renewal.",
                _intro_discount_html(paise, days, comparable=intro_id != "investment_intro"),
                introductory=True, annual_note=_annual_plan_caption(module_key, catalogue)), unsafe_allow_html=True)
        else:
            st.caption(_annual_plan_caption(module_key, catalogue))
        st.info(
            "Subscriber access required. Please sign in or create an account "
            "using Email or Mobile OTP in the Subscriber Account section."
        )
        return False

    if isinstance(auth_data, dict):
        id_token = auth_data.get("idToken") or auth_data.get("id_token")
    else:
        id_token = getattr(auth_data, "idToken", None)

    if not id_token:
        st.error("Your secure login token is unavailable. Please sign in again.")
        return False

    headers = {"Authorization": f"Bearer {id_token}"}
    plan_ids = {
        "fno_index": ["fno_monthly", "fno_6months", "fno_annual"],
        "swing": ["swing_monthly", "swing_6months", "swing_annual"],
        "investment": ["investment_annual"],
    }
    pending_key = f"imt_pending_checkout_{module_key}"

    try:
        import time as _clock
        cached = st.session_state.get("imt_role_cache") or {}
        status_data = cached.get("data") if (cached.get("token") == id_token and
            cached.get("status") == 200 and _clock.time() - cached.get("ts", 0) < 30) else None
        if status_data is None:
            response = requests.get(
                f"{PAYMENT_API_BASE_URL}/subscription-status", headers=headers, timeout=15)
            if response.status_code == 401:
                st.session_state.pop("imt_role_cache", None)
                st.warning("Your secure login session needs refreshing. Please sign in again.")
                if st.button("Retry subscription check", key=f"retry_subscription_check_{module_key}", width='stretch'):
                    st.rerun()
                return False
            response.raise_for_status()
            status_data = response.json()
            st.session_state["imt_role_cache"] = {"token": id_token, "ts": _clock.time(), "data": status_data, "status": 200}
        if not isinstance(status_data, dict):
            raise ValueError("Invalid subscription response")
    except requests.Timeout:
        st.error("Subscription check timed out. Please try again in a moment.")
        return False
    except (requests.RequestException, ValueError) as exc:
        st.error(f"Could not check subscription access: {exc}")
        return False

    if status_data.get("is_admin") is True:
        st.session_state["imt_is_admin"] = True
        st.session_state.pop(pending_key, None)
        st.success("Administrator access verified. All paid modules are unlocked.")
        return True
    st.session_state["imt_is_admin"] = False

    subscription = (status_data.get("subscriptions") or {}).get(module_key, {}) or {}
    if subscription.get("active"):
        st.session_state.pop(pending_key, None)
        st.success("Your subscription is active. Scanner access is unlocked.")
        expiry = subscription.get("expires_at")
        if expiry:
            st.caption(f"Access valid until: {expiry}")
        if subscription.get("intro_active") is True:
            st.caption(_annual_plan_caption(module_key, _fetch_plan_catalogue()))
        return True

    if not NEW_ANALYTICS_SUBSCRIPTIONS_ENABLED:
        st.warning("An active subscription is required for this analytics workspace. New subscriptions are temporarily paused pending service and regulatory review.")
        if st.button("Refresh subscription access", key=f"refresh_subscription_{module_key}", width="stretch"):
            st.rerun()
        return False

    # Existing payment plan IDs retained for analytics software subscriptions. 
    selected_plan_ids = plan_ids.get(module_key, [])
    if not selected_plan_ids:
        st.error("No payment plans are configured for this scanner.")
        return False

    catalogue = _fetch_plan_catalogue()
    if not catalogue:
        st.warning("Subscription plans are temporarily unavailable. Please refresh to retry.")
        if st.button("Retry loading plans", key=f"retry_plans_{module_key}"):
            _fetch_plan_catalogue.clear()
            st.rerun()
        return False
    introductory_eligible = subscription.get("intro_eligible") is True
    introductory_pending = subscription.get("intro_pending") is True
    if introductory_pending:
        st.warning("Your ₹99 first-month order needs reconciliation. Please contact support before making another payment for this module.")
        if st.button("Refresh subscription access", key=f"refresh_intro_pending_{module_key}", width="stretch"):
            st.session_state.pop("imt_role_cache", None)
            st.rerun()
        return False
    if introductory_eligible:
        st.caption("Introductory offer: ₹99 for the first 30 days of this module. One-time payment, no automatic renewal. Regular plans are shown below for your information and can be purchased after the introductory access expires.")
    # F&O and swing offers appear inside the existing monthly cards. Investment
    # previously had annual access only, so show a first-30-day card beside it.
    if module_key == "investment" and introductory_eligible and catalogue.get("investment_intro"):
        selected_plan_ids = ["investment_intro"] + selected_plan_ids
        plans = [("Long-Term Analytics – First Month", "₹99", "30 days of analytics access")] + list(plans)
    st.markdown("""<style>
    .stApp [class*="st-key-subscribe_"] button,
    .stApp [class*="st-key-subscribe_"] button * {color:#fff !important;}
    .stApp [class*="st-key-subscribe_"] button:not(:disabled) {background:linear-gradient(110deg,#047857,#059669) !important;border:1px solid #047857 !important;min-height:44px;font-weight:750;box-shadow:0 4px 12px #04785722;}
    .stApp [class*="st-key-subscribe_"] button:not(:disabled):hover {background:#065f46 !important;}
    .stApp [class*="st-key-subscribe_"] button:disabled {background:#e2e8f0 !important;border-color:#cbd5e1 !important;opacity:1 !important;color:#475569 !important;}
    .stApp [class*="st-key-subscribe_"] button:disabled * {color:#475569 !important;}
    </style>""", unsafe_allow_html=True)
    cols = st.columns(max(1, len(plans)))
    for idx, (plan_name, price_label, billing_note) in enumerate(plans):
        plan_id = selected_plan_ids[idx] if idx < len(selected_plan_ids) else None
        with cols[idx]:
            configured = catalogue.get(plan_id) or {}
            try:
                paise = int(configured.get("amount", 0))
                days = int(configured.get("duration_days", 0))
                if paise <= 0 or days <= 0:
                    raise ValueError("Unavailable plan")
            except (ValueError, TypeError):
                st.caption("This subscription plan is currently unavailable.")
                continue
            introductory = introductory_eligible and plan_id in {"fno_monthly", "swing_monthly", "investment_intro"}
            tag_html = ""
            if introductory:
                offer = configured.get("intro_offer") or {}
                if offer.get("module") != module_key or offer.get("amount") != 9900 or offer.get("duration_days") != 30:
                    st.warning("The first-month offer is temporarily unavailable. Refresh before paying.")
                    continue
                tag_html = _intro_discount_html(paise, days, comparable=plan_id != "investment_intro")
                billing_note = "30 days of analytics access. One-time payment; no automatic renewal."
                if plan_id != "investment_intro":
                    billing_note += f" Subsequent monthly purchase: ₹{paise / 100:,.2f} / {days} days."
                price_label = "₹99"
            else:
                price_label = f"₹{paise / 100:,.2f}"
                billing_note = f"{days} days of analytics access"
            future_plan = introductory_eligible and not introductory
            # Use the same authoritative plan names and amounts shown at checkout.
            plan_name = str(configured.get("name") or plan_name)
            st.markdown(_subscription_card_html(
                plan_name, price_label, billing_note, tag_html, introductory=introductory,
                annual_note=_annual_plan_caption(module_key, catalogue) if introductory else "",
                future_plan=future_plan), unsafe_allow_html=True)
            if not plan_id:
                continue
            if future_plan:
                st.button("Available after first 30 days", key=f"subscribe_{module_key}_{plan_id}", disabled=True, width="stretch")
            else:
                st.button(
                    "Subscribe Now — ₹99" if introductory else "Subscribe Now",
                    key=f"subscribe_{module_key}_{plan_id}",
                    type="primary",
                    width="stretch",
                    on_click=_open_checkout,
                    args=(plan_id, plan_name, price_label, introductory),
                )

    st.caption("After payment, choose **Back to Home Page** and then select **Refresh subscription access**.")
    if st.button("Refresh subscription access", key=f"refresh_subscription_{module_key}", width='stretch'):
        st.session_state.pop("imt_role_cache", None)
        st.rerun()
    return False



def _latest_completed_candle_stats(df: pd.DataFrame, timeframe: str,
                                   now: Optional[pd.Timestamp] = None) -> dict:
    """Report the close of the actual completed signal candle, never a guessed bar."""
    result = {"PreviousCandleMove": "Unavailable", "PreviousCandleChangePct": np.nan,
              "PreviousCandlePoints": np.nan, "SignalCandleTimeIST": "Unavailable",
              "DataAsOfIST": "Unavailable", "MarketDataStatus": "UNAVAILABLE"}
    if df is None or df.empty or not {"Open", "Close"}.issubset(df.columns):
        return result
    now = pd.Timestamp.now(tz=IST) if now is None else pd.Timestamp(now)
    now = now.tz_localize(IST) if now.tzinfo is None else now.tz_convert(IST)
    d = scanner_engine.completed_bars(df.dropna(subset=["Open", "Close"]), timeframe, now)
    if d.empty:
        return result
    row = d.iloc[-1]
    op, cl = float(row["Open"]), float(row["Close"])
    pts = cl - op
    pct = pts / op * 100 if op else np.nan
    end = scanner_engine.candle_end_times(d.index[-1:], timeframe)[-1]
    stamp = end.strftime("%d-%b-%Y %H:%M IST")
    expected = scanner_engine.expected_completed_end(timeframe, now)
    stale = expected is not None and end < expected
    result.update({"PreviousCandlePoints":round(pts,2), "PreviousCandleChangePct":round(pct,2) if np.isfinite(pct) else np.nan,
        "PreviousCandleMove":f"{pts:+.2f} ({pct:+.2f}%)" if np.isfinite(pct) else "Unavailable",
        "SignalCandleTimeIST":stamp, "DataAsOfIST":stamp,
        "MarketDataStatus":"DELAYED/STALE" if stale else "LATEST AVAILABLE (NOT EXCHANGE-GUARANTEED LIVE)"})
    return result


# Separate display-only cache: never use a daily bar fetched before the closing
# auction to substitute for a final intraday candle's Close.
_FINAL_DISPLAY_CLOSES = {}
_FINAL_DISPLAY_RETRY = {}
_FINAL_DISPLAY_LOCK = threading.RLock()


def _final_display_target(target, timeframe):
    return (target is not None and timeframe in scanner_engine.INTRADAY_TFS
            and (window := nse.session(target.date())) is not None and target == window[1])


def _final_display_daily_closes(tickers, target, now):
    """Same-session, unadjusted provider daily Close; only fetch after auction.

    Bypass the intraday/daily history cache, which may hold a provisional close.
    Reuse successes across timeframes/modes; throttle missing-symbol retries.
    No prices from previous dates, LTP or adjusted-close fallback.
    """
    day = target.normalize()
    if nse.as_ist(now) < target + nse.PUBLICATION_DELAY:
        return {}
    date_key = day.date().isoformat()
    tickers = tuple(dict.fromkeys(tickers))
    with _FINAL_DISPLAY_LOCK:
        for cache in (_FINAL_DISPLAY_CLOSES, _FINAL_DISPLAY_RETRY):
            for k in list(cache):
                if k[0] != date_key:
                    cache.pop(k, None)
        mono = time_module.monotonic()
        pending = [t for t in tickers if (date_key, t) not in _FINAL_DISPLAY_CLOSES
                   and mono >= _FINAL_DISPLAY_RETRY.get((date_key, t), 0)]
        if pending:
            def accept(frames, names):
                for t in names:
                    frame = frames.get(t)
                    if frame is None or frame.empty or "Close" not in frame:
                        continue
                    match = scanner_engine._as_ist(frame.index).normalize() == day
                    same = frame.loc[match, "Close"]
                    if len(same) != 1:
                        continue
                    close = float(same.iloc[0])
                    if np.isfinite(close) and close > 0:
                        _FINAL_DISPLAY_CLOSES[(date_key,t)] = close
            for t in pending:
                _FINAL_DISPLAY_RETRY[(date_key,t)] = time_module.monotonic() + 300
            # Same provider priority as completed daily histories. Only missing
            # or wrong-date closes go to the secondary provider.
            if angel_data.is_enabled():
                try:
                    accept(angel_data.fetch_many(pending, "1d", "5d", normalizer=_normalize_single_ohlcv), pending)
                except Exception:
                    logging.getLogger("imt.market_data").exception("Final close Angel lookup failed")
            remaining = [t for t in pending if (date_key,t) not in _FINAL_DISPLAY_CLOSES]
            if remaining:
                try:
                    accept(fetch_batch_ohlcv(remaining, "1d", "5d", _prefer_angel=False), remaining)
                except Exception:
                    logging.getLogger("imt.market_data").exception("Final close Yahoo lookup failed")
            logging.getLogger("imt.market_data").warning(
                "Final display daily closes %s: %d/%d available", date_key,
                sum((date_key,t) in _FINAL_DISPLAY_CLOSES for t in tickers), len(tickers))
        return {t: _FINAL_DISPLAY_CLOSES[(date_key,t)] for t in tickers
                if (date_key,t) in _FINAL_DISPLAY_CLOSES}


def _selected_candle_move(df, timeframe: str, now: pd.Timestamp, *, daily_close=None, ticker=None) -> str:
    """Display only: exact candle Open, session daily Close for the final bar."""
    target = scanner_engine.expected_completed_end(timeframe, now)
    if target is None or df is None or df.empty:
        return "Unavailable"
    idx = scanner_engine._as_ist(df.index)
    ends = scanner_engine.candle_end_times(idx, timeframe)
    match = ends == target
    if timeframe in scanner_engine.INTRADAY_TFS:
        session_start, _ = nse.session(target.date())
        width = pd.Timedelta(minutes=scanner_engine.INTRADAY_TFS[timeframe])
        start = session_start + ((target - session_start - pd.Timedelta(nanoseconds=1)) // width) * width
        match &= idx == start
    candle = scanner_engine._clean(df.loc[match])
    if len(candle) != 1:
        return "Unavailable"
    op, cl = float(candle.iloc[0]["Open"]), float(candle.iloc[0]["Close"])
    final = _final_display_target(target, timeframe)
    if final:
        if daily_close is None:
            return "Unavailable"
        cl = float(daily_close)
    if not np.isfinite(op) or not np.isfinite(cl) or op <= 0 or cl <= 0:
        return "Unavailable"
    points = cl - op
    if ticker in {"^CNXIT", "SBILIFE.NS"}:
        logging.getLogger("imt.market_data").warning(
            "CANDLE MOVE %s %s start=%s end=%s open=%.2f intraday_close=%.2f display_close=%.2f source=%s move=%+.2f",
            ticker, timeframe, candle.index[0], target, op, float(candle.iloc[0]["Close"]), cl,
            "session_daily_close" if final else "intraday_close", points)
    return f"{points:+.2f} ({points / op * 100:+.2f}%)"


def _movement_display_only(frame, movement_source=None, timeframe=None, now=None):
    """Replace just the displayed movement; never feed it into signal/ranking code."""
    if frame is None or frame.empty or "Ticker" not in frame.columns or "PreviousCandleMove" not in frame.columns:
        return frame
    source = frame if movement_source is None else movement_source
    meta = source.attrs.get("imt_display_candle_move", {})
    if timeframe is None:
        timeframe = meta.get("timeframe")
        if not timeframe:
            return frame  # Unrelated scanner tables remain untouched.
    now = pd.Timestamp.now(tz=IST) if now is None else now
    target = scanner_engine.expected_completed_end(timeframe, now)
    out = frame.copy()
    values = {}
    try:
        boundary = pd.Timestamp(meta.get("boundary"))
        if target is not None and boundary.tzinfo is not None and boundary <= target and meta.get("timeframe") == timeframe:
            values = meta.get("values", {})
            # Stale saved rows may show their own movement, never today's value
            # under a different timestamp. MarketDataStatus still marks stale.
            stamps = out["SignalCandleTimeIST"] == boundary.tz_convert(IST).strftime("%d-%b-%Y %H:%M IST")
            out["PreviousCandleMove"] = out["Ticker"].map(values).where(stamps, "Unavailable").fillna("Unavailable")
            return out
    except (ValueError, TypeError, KeyError):
        pass
    out["PreviousCandleMove"] = "Unavailable"
    return out


def _refresh_result_status(df: pd.DataFrame) -> pd.DataFrame:
    """Mark saved results stale as new candles close, without changing their values."""
    if df is None or df.empty or not {"SignalCandleTimeIST", "Timeframe", "MarketDataStatus"} <= set(df.columns):
        return df
    out = df.copy()
    now = pd.Timestamp.now(tz=IST)
    for tf in out["Timeframe"].unique():
        expected = scanner_engine.expected_completed_end(tf, now)
        if expected is None:
            continue
        mask = out["Timeframe"] == tf
        stamps = pd.to_datetime(out.loc[mask, "SignalCandleTimeIST"], format="%d-%b-%Y %H:%M IST", errors="coerce").dt.tz_localize(IST)
        old = stamps.notna() & (stamps < expected)
        out.loc[old[old].index, "MarketDataStatus"] = "DELAYED/STALE"
    return out

def _hide_data_as_of_columns(df: pd.DataFrame) -> pd.DataFrame:
    """Hide redundant data-as-of timestamps from user-facing tables and CSVs only."""
    if df is None:
        return df
    hidden = {"dataasofist", "dailydataasofist"}
    columns = [c for c in df.columns
               if "".join(ch for ch in str(c).casefold() if ch.isalnum()) in hidden]
    return df.drop(columns=columns, errors="ignore")


def _scanner_display_df(df: pd.DataFrame) -> pd.DataFrame:
    """Hide duplicate candle detail columns from tables.

    PreviousCandleMove already contains both points and percentage. Keep the
    numeric fields in the underlying data for ranking, recommendations and
    green/red row styling; remove only their separate display columns.
    """
    if df is None:
        return df
    return _movement_display_only(_refresh_result_status(df)).drop(
        columns=["PreviousCandlePoints", "PreviousCandleChangePct"],
        errors="ignore",
    )


def _index_snapshot_display(snapshot, setups, timeframe, now=None):
    """Keep daily indicators; show actual selected-timeframe candle metadata.

    The selected index scan stores per-symbol movement and coverage even for
    indices that do not qualify as setups. Never substitute a scheduler clock
    or an unrelated daily candle for missing selected-timeframe data.
    """
    out = _scanner_display_df(snapshot).copy()
    if "DataAsOfIST" in out.columns:
        out["DailyDataAsOfIST"] = out["DataAsOfIST"]
    out = out.rename(columns={"Timeframe": "IndicatorTimeframe"})
    out["PreviousCandleMove"] = "Unavailable"
    out["SignalCandleTimeIST"] = "Unavailable"
    out["DataAsOfIST"] = "Unavailable"
    out["MarketDataStatus"] = "UNAVAILABLE"
    if setups is None or "Ticker" not in out.columns:
        return out
    meta = setups.attrs.get("imt_display_candle_move", {})
    if meta.get("timeframe") != timeframe:
        return out
    values = meta.get("values", {})
    # Require actual per-symbol coverage from the selected scan, not the
    # number of ranked setups or the legacy snapshot's five-minute clock.
    missing = setups.attrs.get("imt_missing_or_stale")
    if not isinstance(values, dict) or not isinstance(missing, (list, tuple, set)):
        return out
    try:
        boundary = pd.Timestamp(meta.get("boundary"))
        if pd.isna(boundary) or boundary.tzinfo is None:
            return out
        boundary = boundary.tz_convert(IST)
        now = pd.Timestamp.now(tz=IST) if now is None else pd.Timestamp(now)
        now = now.tz_localize(IST) if now.tzinfo is None else now.tz_convert(IST)
        expected = scanner_engine.expected_completed_end(timeframe, now)
        if (expected is None or boundary > expected or
                scanner_engine.expected_completed_end(timeframe, boundary) != boundary):
            return out
    except (ValueError, TypeError, OverflowError):
        return out
    verified = out["Ticker"].isin(set(values) - set(missing))
    stamp = boundary.strftime("%d-%b-%Y %H:%M IST")
    out.loc[verified, "SignalCandleTimeIST"] = stamp
    out.loc[verified, "DataAsOfIST"] = stamp
    out.loc[verified, "PreviousCandleMove"] = out.loc[verified, "Ticker"].map(values).fillna("Unavailable")
    out.loc[verified, "MarketDataStatus"] = (
        "DELAYED/STALE" if boundary < expected else "LATEST AVAILABLE (NOT EXCHANGE-GUARANTEED LIVE)"
    )
    return out


def _direction_style(df: pd.DataFrame, *, snapshot_movement=False):
    df = _hide_data_as_of_columns(df)
    # Styler.apply/.map require a unique index and unique column names.
    df = df.reset_index(drop=True)
    if df.columns.duplicated().any():
        df = df.loc[:, ~df.columns.duplicated()]
    dark = st.session_state.get("imt_dark", False)
    green, red, ink = ("#143b32", "#482832", "#e6edf7") if dark else ("#dff3e4", "#f8dddd", "#14213d")
    def style_row(row):
        _d = str(row.get("Direction", "")).upper()
        if _d in ("LONG", "SHORT"):
            _c = green if _d == "LONG" else red
            return [f"background-color: {_c}; color: {ink}"] * len(row)
        raw = row.get("PreviousCandleChangePct", row.get("previous_candle_change_pct"))
        if snapshot_movement:
            # Use the selected candle's displayed movement, not daily change.
            raw = str(row.get("PreviousCandleMove", "")).split(" ", 1)[0]
        value = pd.to_numeric(pd.Series([raw]), errors="coerce").iloc[0]
        color = green if pd.notna(value) and value > 0 else (red if pd.notna(value) and value < 0 else "")
        return [f"background-color: {color}; color: {ink}" if color else ""] * len(row)
    return df.style.apply(style_row, axis=1).format(precision=2)

_COMPACT_RENAME = {"QualityRank": "Rank", "ForwardRankScore": "Follow-through", "ForwardHorizonStatus": "Window status", "CombinedRankScore": "Combined", "TechnicalScore": "Score", "Close": "Entry", "StopLoss": "SL", "Target1R": "T1",
                   "Target2R": "T2", "RewardRisk": "R:R", "RiskPct": "Risk%", "TechnicalEvidence": "Why",
                   "PremiumTier": "Tier", "MomentumSpike": "Spike", "PriceActionScore": "PA",
                   "EntryPattern": "Pattern", "StructureScore": "Str", "TierChecks": "Checks",
                   "PriorRedRun": "Run", "RedLegScore": "Leg",
                   "AccelerationMode": "5m Momentum", "AccelerationSignalIST": "5m Signal Time",
                   "AccelerationLocalRVOL": "Local RVOL"}
_COMPACT_ORDER = ["Rank", "Ticker", "Direction", "Timeframe", "5m Momentum", "5m Signal Time", "Local RVOL", "Tier", "Spike", "Pattern", "Grade", "Follow-through", "Window status", "Combined", "Score", "Run", "Leg", "PA", "Str", "Entry", "SL", "T1", "T2",
                  "R:R", "Risk%", "Qty", "Why"]


def _compact_trade_view(df: pd.DataFrame, risk_amount: float) -> pd.DataFrame:
    """Trade-plan view: what to buy/sell, where the stop and targets are, and how many shares
    risk about `risk_amount` rupees if the stop is hit. Everything else lives under 'All details'."""
    out = df.copy()
    entry = pd.to_numeric(out.get("Close"), errors="coerce")
    stop = pd.to_numeric(out.get("StopLoss"), errors="coerce")
    per_share = (entry - stop).abs()
    out["Qty"] = np.floor(risk_amount / per_share.where(per_share > 0)).astype("Int64")
    out = out.rename(columns=_COMPACT_RENAME)
    out = out.loc[:, ~out.columns.duplicated()]  # rename can collide with an existing column
    return out[[c for c in _COMPACT_ORDER if c in out.columns]].reset_index(drop=True)


def _render_scan_table(df: pd.DataFrame, key: str, module_key=None) -> None:
    """Compact, decision-ready table (A/B grades first) with the full column set one tap away."""
    if not _verified_private_admin():
        if module_key and _verified_live_research(module_key):
            _render_subscriber_research_table(df, key, module_key)
        else:
            st.warning("Verified research access required.")
        return
    needed = {"Direction", "TechnicalScore", "StopLoss", "Close"}
    if df is None or df.empty or not needed <= set(df.columns):
        st.dataframe(_direction_style(_scanner_display_df(df)), width='stretch', hide_index=True)
        return
    c1, c2 = st.columns(2)
    with c1:
        ab_only = st.checkbox("Grade A/B only", value=False, key=f"{key}_ab_only")
    with c2:
        risk_amount = st.number_input("Risk per trade (\u20b9)", min_value=100, value=1000, step=100, key=f"{key}_risk")
    if "PremiumTier" in df.columns:
        available = sorted(pd.to_numeric(df["PremiumTier"], errors="coerce").dropna().astype(int).unique().tolist())
        selected = st.multiselect("Tier filter (private research)", available, default=available, key=f"{key}_tiers")
        df = df.loc[pd.to_numeric(df["PremiumTier"], errors="coerce").isin(selected)]
        if df.empty:
            st.info("No rows match the selected tiers.")
            return
    view = df
    if ab_only and "Grade" in df.columns:
        keep = df["Grade"].isin(["A", "B"])
        if "PremiumTier" in df.columns:
            keep = keep | (pd.to_numeric(df["PremiumTier"], errors="coerce").fillna(0) >= 1)
        if "AccelerationPriority" in df.columns:
            keep |= pd.to_numeric(df["AccelerationPriority"], errors="coerce").fillna(0).gt(0)
        view = df[keep]
        hidden = len(df) - len(view)
        if view.empty:
            st.info(f"No Grade A/B setups right now ({hidden} Grade C hidden). Untick the box to see them.")
        elif hidden:
            st.caption(f"{len(view)} shown, {hidden} lower-grade (C) hidden.")
    if not view.empty:
        st.dataframe(_direction_style(_compact_trade_view(view, float(risk_amount))), width='stretch', hide_index=True)
        if "ForwardRankScore" in view.columns:
            st.caption("Follow-through research: next-open underlying move, fixed timeframe horizon. Confirmed candidates first; watch and inadequate remaining session-time observations later. Not a win probability.")
        elif "AccelerationPriority" in view.columns and pd.to_numeric(view["AccelerationPriority"], errors="coerce").fillna(0).gt(0).any():
            st.caption("5m Early Momentum comes first, then Pre-Spike Watch (not an entry), then original tiers. Local RVOL is not same-slot RVOL. Watch-only has no trade plan.")
        st.caption("Tier 3 = HCLTECH-type red-leg reversal (highest original tier): Run = consecutive opposite-colour candles before "
                   "the entry candle, Leg = how completely the entry candle recaptured that leg (0-100).")
        st.caption("Entry = signal candle close (place the order on the next bar). Qty = shares so a stop-out "
                   "loses about your risk amount; round to lot size for F&O. Score is evidence, not win probability.")
    with st.expander("All details (ATR, RSI, pivots, sector, news, fundamentals...)"):
        st.dataframe(_direction_style(_scanner_display_df(df)), width='stretch', hide_index=True)


def _format_ist_timestamp(value):
    if value in (None, "", "Unavailable"): return value
    try:
        ts = pd.Timestamp(value)
        if ts.tzinfo is None: ts = ts.tz_localize("UTC")
        return ts.tz_convert(IST).strftime("%d-%b-%Y %H:%M:%S IST")
    except Exception: return str(value)

@st.cache_data(ttl=60, max_entries=2, show_spinner=False)
def _index_daily_frames(tickers: Tuple[str, ...], minute_key: int) -> Dict[str, pd.DataFrame]:
    return _scan_batch_ohlcv(list(tickers), "1d", "1y")


_DAILY_BIAS_CACHE = {}


def _cached_daily_bias(tickers: Tuple[str, ...], daily_key: str, *, worker=False) -> Dict[str, str]:
    key = (tickers, daily_key)
    now = time_module.monotonic()
    with _CLOSED_CACHE_LOCK:
        hit = _DAILY_BIAS_CACHE.get(key)
        if hit and now < hit[0]:
            return dict(hit[1])
    frames = _scan_batch_ohlcv(list(tickers), "1d", "1y", completed_only=True)
    expected = scanner_engine.expected_completed_end("1d")
    if str(expected) != daily_key:
        return {}  # Do not cache trend context for a different completed session.
    bias = scanner_engine.daily_bias_map(frames)
    with _CLOSED_CACHE_LOCK:
        if len(_DAILY_BIAS_CACHE) >= 4:
            _DAILY_BIAS_CACHE.pop(next(iter(_DAILY_BIAS_CACHE)))
        _DAILY_BIAS_CACHE[key] = (now + 900, dict(bias))
    return bias


_QUANT_DAILY_CONTEXT = {}

def _cached_institutional_daily(tickers, boundary):
    """Same-or-earlier completed daily date; never use later closes in weekly/monthly ranking."""
    end = scanner_engine.expected_completed_end("1d", boundary)
    if end is None:
        return [], {}
    key = (tuple(tickers), str(end))
    now = time_module.monotonic()
    with _CLOSED_CACHE_LOCK:
        hit = _QUANT_DAILY_CONTEXT.get(key)
        if hit and now < hit[0]:
            return list(hit[1]), dict(hit[2])
    frames = _scan_batch_ohlcv(list(tickers), "1d", "1y", completed_only=True, cutoff=end)
    rows, above200 = [], {}
    for ticker, df in frames.items():
        try:
            verified = _verified_completed_history(df,"1d",end,end)
            if verified is None:
                continue
            if len(verified)>=200:
                above200[ticker] = bool(verified.Close.iloc[-1]>=verified.Close.tail(200).mean())
            q = scanner_engine.institutional_observation(verified,"1d",end,investment=True)
            if q is not None:
                rows.append({"ticker":ticker,**q})
        except (ValueError,TypeError,KeyError):
            continue
    with _CLOSED_CACHE_LOCK:
        while len(_QUANT_DAILY_CONTEXT)>=6:
            _QUANT_DAILY_CONTEXT.pop(next(iter(_QUANT_DAILY_CONTEXT)))
        _QUANT_DAILY_CONTEXT[key] = (now+900,tuple(rows),dict(above200))
    return rows, above200


_WARM_READY = {}
_WARM_LOCK = threading.Lock()
_WARM_SELECTION = None
_WARM_THREAD = None
_WARM_GENERATION = 0
_WARM_LAST_ATTEMPT = None


def _ready_key(tickers, interval, boundary, kwargs):
    return (tickers, interval, boundary, tuple(sorted(kwargs.items())))


def _warm_lookup(tickers, interval, boundary, kwargs):
    key = _ready_key(tickers, interval, boundary, kwargs)
    with _CLOSED_CACHE_LOCK:
        hit = _WARM_READY.get(key)
        if hit and time_module.monotonic() < hit[0]:
            return hit[1].copy()
    return None


def _schedule_fno_precompute(tickers, interval, **kwargs):
    """One best-effort worker for the most recently viewed authorized F&O selection.

    No Streamlit APIs or user data in the worker. Shared scan lock and provider
    throttles remain in force. Warm the next completed candle only, then stop (65-minute maximum idle wait).
    """
    global _WARM_SELECTION, _WARM_THREAD, _WARM_LAST_ATTEMPT
    now = pd.Timestamp.now(tz=IST)
    if not nse.is_market_open(now):
        return
    boundary = scanner_engine.expected_completed_end(interval, now)
    with _WARM_LOCK:
        _WARM_SELECTION = (tickers, interval, dict(kwargs), time_module.monotonic())
        # The foreground scan just handled this candle. Warm only subsequent ones.
        _WARM_LAST_ATTEMPT = (_WARM_GENERATION, _ready_key(tickers, interval, str(boundary), kwargs), True)
        if _WARM_THREAD is None or not _WARM_THREAD.is_alive():
            _WARM_THREAD = threading.Thread(target=_fno_precompute_loop, name="imt-fno-warm", daemon=True)
            _WARM_THREAD.start()


def _fno_precompute_loop():
    global _WARM_THREAD, _WARM_LAST_ATTEMPT
    logger = logging.getLogger("imt.market_data")
    try:
        while True:
            with _WARM_LOCK:
                selection, generation = _WARM_SELECTION, _WARM_GENERATION
                if selection is None or time_module.monotonic() - selection[3] > 3900:
                    _WARM_THREAD = None
                    return
            tickers, interval, kwargs, _ = selection
            now = pd.Timestamp.now(tz=IST)
            boundary = scanner_engine.expected_completed_end(interval, now)
            if boundary is None:
                time_module.sleep(5)
                continue
            active = nse.is_market_open(now)
            if not active:
                return
            key = _ready_key(tickers, interval, str(boundary), kwargs)
            attempt = (generation, key, active)
            # Allow the provider a short grace period after a newly closed live candle.
            if attempt != _WARM_LAST_ATTEMPT and (not active or (now-boundary).total_seconds() >= 12):
                # Never start a second heavy job alongside a foreground scanner.
                if scanner_engine.SCAN_LOCK.acquire(blocking=False):
                    valid = False
                    try:
                        with _WARM_LOCK:
                            current = _WARM_SELECTION
                            valid = generation == _WARM_GENERATION and current is not None and current[:3] == selection[:3]
                        if valid:
                            _WARM_LAST_ATTEMPT = attempt
                            if _warm_lookup(tickers, interval, str(boundary), kwargs) is None:
                                result = _scan_custom_universe_core(tickers, interval=interval, candle_key=str(boundary), _precompute=True, **kwargs)
                                # No long recovery requests in speculative work. If incomplete,
                                # foreground scan still retries normally using cached good history.
                                if result.attrs.get("imt_full_fresh_universe", False) and str(scanner_engine.expected_completed_end(interval)) == str(boundary):
                                    _store_warm_result(key, result)
                                logger.warning("F&O precompute finished %s, candle %s", interval, boundary)
                    except Exception as exc:
                        logger.warning("F&O precompute unavailable: %s", type(exc).__name__)
                    finally:
                        scanner_engine.SCAN_LOCK.release()
                    with _WARM_LOCK:
                        if valid and _WARM_SELECTION == selection:
                            _WARM_THREAD = None
                            return
            time_module.sleep(5)
    finally:
        with _WARM_LOCK:
            if _WARM_THREAD is threading.current_thread():
                _WARM_THREAD = None


def _store_warm_result(key, result):
    with _CLOSED_CACHE_LOCK:
        if len(_WARM_READY) >= 6:
            _WARM_READY.pop(next(iter(_WARM_READY)))
        _WARM_READY[key] = (time_module.monotonic() + max(1, int(os.environ.get("IMT_SCAN_CACHE_TTL", "15"))), result.copy())


def _scan_custom_universe(tickers_tuple: Tuple[str, ...], interval: str = "1d", **kwargs) -> pd.DataFrame:
    # One heavy scan per process. Cache hits still return immediately after the
    # preceding scan releases its lock; cache keys change at candle boundaries.
    with scanner_engine.SCAN_LOCK:
        now = pd.Timestamp.now(tz=IST)
        boundary = scanner_engine.expected_completed_end(interval, now)
        key = str(boundary) if boundary is not None else str(now.floor("min"))
        active = nse.is_market_open(now)
        if active:
            hit = _warm_lookup(tickers_tuple, interval, key, kwargs)
            if hit is not None:
                logging.getLogger("imt.market_data").warning("Live precomputed scan HIT %s %s", kwargs.get("source_tag", "paid_scanner"), interval)
                return _refresh_result_status(hit)
            return _scan_custom_universe_cached(tickers_tuple, interval=interval, candle_key=key, **kwargs)
        return _closed_scan_cached(tickers_tuple, interval=interval, candle_key=key, **kwargs)


def _closed_scan_cached(tickers_tuple, interval, candle_key, **kwargs):
    key = (tickers_tuple, interval, candle_key, str(pd.Timestamp.now(tz=IST).date()), tuple(sorted(kwargs.items())))
    with _CLOSED_CACHE_LOCK:
        hit = _CLOSED_SCAN_CACHE.get(key)
        if hit and time_module.monotonic() < hit[0]:
            logging.getLogger("imt.market_data").warning("Closed scan cache HIT %s %s", kwargs.get("source_tag", "paid_scanner"), interval)
            return _refresh_result_status(hit[1])
    # The original short result cache remains the fallback for stale or empty scans.
    result = _scan_custom_universe_cached(tickers_tuple, interval=interval, candle_key="closed:" + candle_key, **kwargs)
    # Short-lived partial reuse is honest: coverage stays attached to the
    # result and is displayed. Never cache a stale displayed signal here.
    full = result.attrs.get("imt_full_fresh_universe", False)
    missing = result.attrs.get("imt_missing_or_stale", [])
    total = result.attrs.get("imt_universe_size", 0)
    fresh_rows = result.empty or ("MarketDataStatus" in result and result["MarketDataStatus"].str.startswith("LATEST AVAILABLE", na=False).all())
    partial = bool(total and missing and len(missing) / total <= 0.05 and not result.empty)
    if fresh_rows and (full or partial):
        with _CLOSED_CACHE_LOCK:
            if len(_CLOSED_SCAN_CACHE) >= 6:
                _CLOSED_SCAN_CACHE.pop(next(iter(_CLOSED_SCAN_CACHE)))
            _CLOSED_SCAN_CACHE[key] = (time_module.monotonic() + (300 if full else 45), result.copy())
        logging.getLogger("imt.market_data").warning("Closed scan cache STORE %s %s: full_fresh=%s missing=%d", kwargs.get("source_tag", "paid_scanner"), interval, full, len(missing))
    else:
        logging.getLogger("imt.market_data").warning("Closed scan cache SKIP %s %s: full_fresh=%s, rows=%d", kwargs.get("source_tag", "paid_scanner"), interval, full, len(result))
    return result


def _clear_market_scan_caches():
    global _WARM_SELECTION, _WARM_GENERATION, _WARM_LAST_ATTEMPT
    with scanner_engine.SCAN_LOCK:
        with _WARM_LOCK:
            _WARM_SELECTION = None
            _WARM_GENERATION += 1
            _WARM_LAST_ATTEMPT = None
        with _CLOSED_CACHE_LOCK:
            _CLOSED_SCAN_CACHE.clear()
            _CLOSED_BATCH_CACHE.clear()
            _YAHOO_SESSION_SEEDS.clear()
            _HISTORY_RETRY_AFTER.clear()
            _DAILY_BIAS_CACHE.clear()
            _WARM_READY.clear()
        with _FINAL_DISPLAY_LOCK:
            _FINAL_DISPLAY_CLOSES.clear()
            _FINAL_DISPLAY_RETRY.clear()
        _scan_custom_universe_cached.clear()
        _index_daily_frames.clear()
        _cached_single_tf_scan.clear()
        fetch_realtime_stock_chart_data.clear()
        angel_data.clear_ohlcv_cache()
        clear_snapshot_cache()


@st.cache_data(ttl=int(os.environ.get("IMT_SCAN_CACHE_TTL", "15")), max_entries=6, show_spinner=False)
def _scan_custom_universe_cached(
    tickers_tuple: Tuple[str, ...],
    interval: str = "1d",
    period: str = "1y",
    lookback_days: int = 20,
    min_return_pct: Optional[float] = None,
    max_return_pct: Optional[float] = None,
    above_sma50: bool = False,
    above_sma200: bool = False,
    source_tag: str = "paid_scanner",
    momentum_lookback_bars: Optional[int] = None,
    legacy_snapshot: bool = False,
    candle_key: str = "",
) -> pd.DataFrame:
    return _scan_custom_universe_core(tickers_tuple, interval=interval, period=period,
        lookback_days=lookback_days, min_return_pct=min_return_pct, max_return_pct=max_return_pct,
        above_sma50=above_sma50, above_sma200=above_sma200, source_tag=source_tag,
        momentum_lookback_bars=momentum_lookback_bars, legacy_snapshot=legacy_snapshot, candle_key=candle_key)


def _scan_custom_universe_core(
    tickers_tuple: Tuple[str, ...],
    interval: str = "1d",
    period: str = "1y",
    lookback_days: int = 20,
    min_return_pct: Optional[float] = None,
    max_return_pct: Optional[float] = None,
    above_sma50: bool = False,
    above_sma200: bool = False,
    source_tag: str = "paid_scanner",
    momentum_lookback_bars: Optional[int] = None,
    legacy_snapshot: bool = False,
    candle_key: str = "",
    _precompute: bool = False,
    _scheduled_cutoff: Optional[pd.Timestamp] = None,
) -> pd.DataFrame:
    started = time_module.perf_counter()
    cfg = ScannerConfig(tickers=list(tickers_tuple), latest_only=True, recent_bars_fallback=1)
    rows: List[dict] = []

    # ---- new scanner engine (long + short, multi-timeframe) ---------------
    use_new = (not legacy_snapshot) and ("investment" not in source_tag)
    _intraday_tfs = {"5m", "10m", "15m", "30m"}
    if "swing" in source_tag:
        engine_kind = "swing"
    elif "positional" in source_tag:
        engine_kind = "positional"
    elif "intraday" in source_tag:
        engine_kind = "intraday"
    else:  # index setups follow the chosen timeframe
        engine_kind = "intraday" if interval in _intraday_tfs else "positional"
    daily_bias: Dict[str, str] = {}
    if use_new and engine_kind == "intraday" and interval in _intraday_tfs and ("fno" in source_tag or "index" in source_tag):
        try:  # higher-timeframe confluence: daily trend direction
            daily_key = str(scanner_engine.expected_completed_end("1d"))
            daily_bias = _cached_daily_bias(tickers_tuple, daily_key, worker=_scheduled_cutoff is not None)
        except Exception:
            daily_bias = {}

    # Capture after daily context is ready, before requesting intraday data.
    # All symbols in this pass use the same cutoff; do not treat a bar fetched
    # while forming as completed just because calculation took a long time.
    scan_cutoff = pd.Timestamp.now(tz=IST) if _scheduled_cutoff is None else _scheduled_cutoff
    if legacy_snapshot and tickers_tuple == tuple(INDEX_TICKERS):
        ohlcv_map = (_scan_batch_ohlcv(list(tickers_tuple), "1d", "1y") if _scheduled_cutoff is not None else _index_daily_frames(tickers_tuple, int(time_module.time() // 60)))
    elif _scheduled_cutoff is not None and interval == "1d" and source_tag in {"paid_swing_scanner", "paid_investment_scanner"}:
        # Completed-session histories only. Do not reuse a cache populated by
        # another module before the daily closing-price publication window.
        ohlcv_map = _scan_batch_ohlcv(list(tickers_tuple), "1d", PAID_FNO_PERIODS[interval],
                                      completed_only=True, cutoff=scan_cutoff,
                                      cache_namespace="paid_daily_close")
    elif not use_new and interval == "1d":
        ohlcv_map = _scan_batch_ohlcv(list(tickers_tuple), "1d", PAID_FNO_PERIODS[interval])
    elif interval in PAID_FNO_TIMEFRAMES:
        ohlcv_map = _fetch_paid_timeframe(list(tickers_tuple), interval, scan_cutoff if (use_new or source_tag=="paid_investment_scanner") else None,
                                          recover_stale=(not _precompute or _scheduled_cutoff is not None),
                                          recovery_limit=6 if _scheduled_cutoff is not None else None)
    else:
        ohlcv_map = _scan_batch_ohlcv(list(tickers_tuple), interval, period, cfg.batch_size)
    # Coverage is tracked for all requested symbols, including non-candidates.
    # It is never inferred from the number of displayed signals.
    expected = scanner_engine.expected_completed_end(interval, scan_cutoff)
    missing_or_stale = []
    for t in dict.fromkeys(tickers_tuple):
        frame = ohlcv_map.get(t)
        if frame is None or frame.empty or expected is None:
            missing_or_stale.append(t)
            continue
        bars = scanner_engine.completed_bars(frame, interval, scan_cutoff)
        if bars.empty or scanner_engine._clean(bars.tail(1)).empty or scanner_engine.candle_end_times(bars.index[-1:], interval)[0] != expected:
            missing_or_stale.append(t)
    full_fresh_universe = not missing_or_stale
    if _precompute and _scheduled_cutoff is None and not full_fresh_universe:
        empty = pd.DataFrame()
        empty.attrs.update(imt_full_fresh_universe=False, imt_missing_or_stale=missing_or_stale,
                           imt_universe_size=len(set(tickers_tuple)))
        return empty
    movement_meta = None
    display_daily_closes = {}
    if source_tag in {"paid_index_setups", "paid_fno_intraday", "paid_fno_positional"}:
        final_display = _final_display_target(expected, interval)
        if final_display:
            display_daily_closes = _final_display_daily_closes(tickers_tuple, expected, scan_cutoff)
        movement_meta = {"timeframe": interval, "boundary": str(expected), "values": {},
                         "final_close_pending": bool(final_display and any(t not in display_daily_closes for t in tickers_tuple if t not in missing_or_stale))}
        if source_tag == "paid_index_setups":
            movement_meta["values"] = {t: _selected_candle_move(ohlcv_map.get(t), interval, scan_cutoff,
                daily_close=display_daily_closes.get(t), ticker=t) for t in tickers_tuple}
    data_elapsed = time_module.perf_counter() - started
    scheduled_daily_paid = _scheduled_cutoff is not None and source_tag in {"paid_swing_scanner", "paid_investment_scanner"}
    unavailable = set(missing_or_stale) if (scheduled_daily_paid or use_new) else set()
    # Sector move + day behaviour for THIS timeframe, from the frames already loaded (no extra API calls).
    # Small per-ticker summaries only; frames are still released one by one in the loop below.
    sector_ctx_map: Dict[str, dict] = {}
    if use_new:
        try:
            sector_ctx_map = scanner_engine.sector_context_map(
                ohlcv_map, interval, scan_cutoff, SECTOR_BY_SYMBOL, skip=unavailable, daily_bias=daily_bias)
        except Exception:
            logging.getLogger("imt.market_data").exception("Sector context unavailable; scoring without it")
            sector_ctx_map = {}
    # Independent full-universe research, on existing data only. Private attrs,
    # not a replacement for model ranks or customer factual rankings.
    quant_enabled = source_tag in {"paid_fno_intraday", "paid_fno_positional", "paid_swing_scanner", "paid_investment_scanner"}
    quant_investment = source_tag == "paid_investment_scanner"
    quant_rows = []
    investment_rows = []
    investment_above200 = {}
    if quant_enabled and interval!="1d" and expected is not None:
        try:
            investment_rows, investment_above200 = _cached_institutional_daily(tickers_tuple, expected)
        except Exception:
            logging.getLogger("imt.market_data").exception("Daily institutional context unavailable; original rank retained if needed")
    quant_missing = set(missing_or_stale)
    def quant_meta():
        if not quant_enabled:
            return {}
        from institutional_quant import rank_trading, rank_investment
        evaluated_rows = investment_rows if quant_investment else quant_rows
        ranked = rank_investment(investment_rows) if quant_investment else rank_trading(quant_rows)
        return {"imt_institutional_shadow": {"boundary": str(expected), "timeframe": interval,
            "mode": "investment" if quant_investment else "trading",
            "universe": len(set(tickers_tuple)), "evaluated": len(evaluated_rows),
            "missing_or_insufficient": len(set(tickers_tuple)-{r["ticker"] for r in evaluated_rows}),
            "rows": ranked}}
    for tkr in list(ohlcv_map):
        df = ohlcv_map.pop(tkr)  # free each processed frame rather than retaining the whole universe
        if quant_enabled and tkr not in quant_missing:
            try:
                q = scanner_engine.institutional_observation(df, interval, scan_cutoff,
                            investment=False, sector_ctx=sector_ctx_map.get(tkr))
                if q is not None:
                    quant_rows.append({"ticker": tkr, **q})
                if interval=="1d":
                    inv = scanner_engine.institutional_observation(df, "1d", scan_cutoff, investment=True)
                    if inv is not None:
                        investment_rows.append({"ticker":tkr,**inv})
            except Exception:
                logging.getLogger("imt.market_data").exception("Institutional shadow unavailable for %s", tkr)
        if tkr in unavailable:
            continue  # do not mix older symbol candles into a new daily scan
        if use_new or quant_investment:
            if tkr in quant_missing:
                continue
            df = scanner_engine.completed_bars(df, interval, scan_cutoff)
            if df is None or df.empty:
                continue
            df = scanner_engine._clean(df)
        required_bars = max(
            lookback_days + 2,
            200 if above_sma200 and not (quant_investment and interval!="1d") else (50 if above_sma50 else 20),
        )
        if df is None or len(df) < required_bars:
            continue
        close = df["Close"]
        last_close = float(close.iloc[-1])
        prev_close = float(close.iloc[-2]) if len(close) > 1 else last_close
        day_chg_pct = ((last_close - prev_close) / prev_close * 100.0) if prev_close else 0.0

        requested_lb = int(momentum_lookback_bars if momentum_lookback_bars is not None else lookback_days)
        lb_idx = min(max(1, requested_lb), len(close) - 1)
        base_price = float(close.iloc[-(lb_idx + 1)])
        win_ret_pct = ((last_close - base_price) / base_price * 100.0) if base_price else 0.0

        sma20 = float(close.tail(20).mean())
        sma50 = float(close.tail(50).mean()) if len(close) >= 50 else np.nan
        sma200 = float(close.tail(200).mean()) if len(close) >= 200 else np.nan
        if min_return_pct is not None and win_ret_pct < min_return_pct:
            continue
        if max_return_pct is not None and win_ret_pct > max_return_pct:
            continue
        if above_sma50 and (not np.isfinite(sma50) or last_close < sma50):
            continue
        if above_sma200:
            if quant_investment and interval!="1d":
                if investment_above200.get(tkr) is not True:
                    continue
            elif not np.isfinite(sma200) or last_close < sma200:
                continue

        ev = None
        if use_new:
            ev = scanner_engine.evaluate(df, interval, engine_kind, daily_bias.get(tkr), sector_ctx=sector_ctx_map.get(tkr), live_cutoff=scan_cutoff)
            if ev is None:
                continue

        # Momentum/confirmation indicators calculated from the same OHLCV series.
        delta = close.diff()
        gain = delta.clip(lower=0).ewm(alpha=1/14, adjust=False, min_periods=14).mean()
        loss = (-delta.clip(upper=0)).ewm(alpha=1/14, adjust=False, min_periods=14).mean()
        rs = gain / loss.replace(0, np.nan)
        rsi14 = float((100 - (100 / (1 + rs))).iloc[-1]) if len(close) >= 15 else np.nan
        ema12 = close.ewm(span=12, adjust=False).mean()
        ema26 = close.ewm(span=26, adjust=False).mean()
        macd_line = ema12 - ema26
        macd_signal = macd_line.ewm(span=9, adjust=False).mean()
        macd_hist = float((macd_line - macd_signal).iloc[-1])
        volume = pd.to_numeric(df.get("Volume", pd.Series(index=df.index, dtype=float)), errors="coerce")
        avg_volume20 = float(volume.tail(20).mean()) if volume.notna().sum() >= 10 else np.nan
        latest_volume = float(volume.iloc[-1]) if len(volume) and pd.notna(volume.iloc[-1]) else np.nan
        relative_volume = latest_volume / avg_volume20 if np.isfinite(avg_volume20) and avg_volume20 > 0 and np.isfinite(latest_volume) else np.nan
        high_52w = float(close.tail(252).max())
        dist_high_pct = ((last_close - high_52w) / high_52w * 100.0) if high_52w else 0.0

        trend_tag = (
            "Strong Uptrend"
            if (np.isfinite(sma50) and last_close >= sma50 and last_close >= sma20)
            else ("Pullback / Base" if (np.isfinite(sma50) and last_close >= sma50) else "Below 50-DMA")
        )
        if legacy_snapshot:
            stop_loss = round(min(float(df["Low"].tail(5).min()), last_close * 0.96), 2)
            risk_per_share = max(last_close - stop_loss, last_close * 0.01)
            atr = np.nan
        else:
            prev_close_series = close.shift(1)
            tr = pd.concat([(df["High"]-df["Low"]).abs(), (df["High"]-prev_close_series).abs(), (df["Low"]-prev_close_series).abs()], axis=1).max(axis=1)
            atr = float(tr.tail(14).mean()) if len(tr.dropna()) >= 5 else float(df["High"].iloc[-1]-df["Low"].iloc[-1])
            swing_low = float(df["Low"].tail(5).min())
            stop_loss = round(min(swing_low, last_close - 1.5 * max(atr, 0.0)), 2)
            risk_per_share = last_close - stop_loss
            if not np.isfinite(risk_per_share) or risk_per_share <= 0:
                continue
        target_1r = round(last_close + risk_per_share, 2)
        target_2r = round(last_close + 2.0 * risk_per_share, 2)

        candle_stats = _latest_completed_candle_stats(df, interval, scan_cutoff)
        if not use_new:
            # Legacy snapshot/investment metrics may intentionally include a
            # forming bar. Preserve their calculation and distinguish it from
            # the previous completed signal candle.
            latest_open = pd.Timestamp(df.index[-1])
            latest_open = latest_open.tz_localize(IST) if latest_open.tzinfo is None else latest_open.tz_convert(IST)
            latest_end = scanner_engine.candle_end_times(df.index[-1:], interval)[0]
            if latest_end > scan_cutoff:
                candle_stats["DataAsOfIST"] = latest_open.strftime("%d-%b-%Y" if interval in {"1d", "1w", "1mo"} else "%d-%b-%Y %H:%M IST") + " (forming)"
        row_dict = (
            {
                "Ticker": tkr,
                **candle_stats,
                "Close": round(last_close, 2),
                "DayChgPct": round(day_chg_pct, 2),
                ("Ret_" + str(lookback_days) + "d_Pct") if legacy_snapshot else "MomentumReturnPct": round(win_ret_pct, 2),
                **({"ATR14": round(atr, 2)} if not legacy_snapshot else {}),
                "SMA20": round(sma20, 2),
                "SMA50": round(sma50, 2) if np.isfinite(sma50) else np.nan,
                "SMA200": round(sma200, 2) if np.isfinite(sma200) else np.nan,
                "RSI14": round(rsi14, 2) if np.isfinite(rsi14) else np.nan,
                "MACDHistogram": round(macd_hist, 4) if np.isfinite(macd_hist) else np.nan,
                "RelativeVolume20": round(relative_volume, 2) if np.isfinite(relative_volume) else np.nan,
                "FromHighPct": round(dist_high_pct, 2),
                "Setup": trend_tag,
                "StopLoss": stop_loss,
                "Target1R": target_1r,
                "Target2R": target_2r,
                "Source": source_tag,
            }
        )
        if use_new:
            row_dict.update(ev)
        if quant_enabled:
            try:
                direction = "LONG" if quant_investment else ev.get("Direction") if ev else None
                forward = scanner_engine.forward_observation(df, interval, scan_cutoff, direction)
                if forward is not None:
                    row_dict.update(forward)
            except Exception:
                logging.getLogger("imt.market_data").exception("Forward horizon research unavailable for %s", tkr)
        if movement_meta is not None and source_tag != "paid_index_setups":
            movement_meta["values"][tkr] = _selected_candle_move(df, interval, scan_cutoff, daily_close=display_daily_closes.get(tkr), ticker=tkr)
        rows.append(row_dict)

    technical_elapsed = time_module.perf_counter() - started - data_elapsed
    if not rows:
        logging.getLogger("imt.market_data").warning("Scan %s %s: data %.2fs, technical %.2fs, no candidates", source_tag, interval, data_elapsed, technical_elapsed)
        empty = pd.DataFrame()
        empty.attrs.update(imt_full_fresh_universe=full_fresh_universe,
                           imt_missing_or_stale=missing_or_stale, imt_universe_size=len(set(tickers_tuple)))
        if movement_meta is not None:
            empty.attrs["imt_display_candle_move"] = movement_meta
        empty.attrs.update(quant_meta())
        return empty
    sort_col = f"Ret_{lookback_days}d_Pct" if legacy_snapshot else "MomentumReturnPct"
    result = pd.DataFrame(rows)
    result["Timeframe"] = interval
    if use_new and "TechnicalScore" in result.columns:
        result = scanner_engine.rank_scan(result)   # premium (4-Dec type) candles first, then score
    else:
        result = result.sort_values(by=[sort_col, "DayChgPct"], ascending=[False, False]).reset_index(drop=True)
    if not legacy_snapshot:
        result = _add_precision_intelligence(result, source_tag)
        engine = (
            "investment" if "investment" in source_tag else
            "swing" if "swing" in source_tag else
            "fno_intraday" if "intraday" in source_tag else
            "fno_positional" if "positional" in source_tag else
            "fno_index"
        )
        try:
            result = enrich_candidates(result, engine=engine, max_detail=30)
        except Exception as exc:
            result["PrecisionDataStatus"] = f"Enrichment unavailable: {type(exc).__name__}"
            result["PrecisionRank"] = np.arange(1, len(result) + 1)
        if "TechnicalScore" in result.columns:   # enrichment must not push top-tier candles down
            result = scanner_engine.rank_scan(result)
            if "QualityRank" in result.columns:
                result["QualityRank"] = np.arange(1, len(result) + 1)
    if quant_enabled:
        horizon = "investment" if quant_investment else ("intraday" if interval in {"5m","10m","15m","30m"} and engine_kind=="intraday" else "positional")
        try:
            result = scanner_engine.rank_with_institutional_context(result, quant_rows, investment_rows,
                        timeframe=interval, horizon=horizon)
            result = scanner_engine.rank_forward_candidates(result, interval)
        except Exception:
            logging.getLogger("imt.market_data").exception("Combined rank unavailable; preserving original ranking")
    logging.getLogger("imt.market_data").warning("Scan %s %s: data %.2fs, technical %.2fs, ranking %.2fs, total %.2fs", source_tag, interval, data_elapsed, technical_elapsed, time_module.perf_counter()-started-data_elapsed-technical_elapsed, time_module.perf_counter()-started)
    result.attrs.update(imt_full_fresh_universe=full_fresh_universe,
                        imt_missing_or_stale=missing_or_stale, imt_universe_size=len(set(tickers_tuple)))
    if movement_meta is not None:
        result.attrs["imt_display_candle_move"] = movement_meta
    result.attrs.update(quant_meta())
    return _refresh_result_status(result)



def _add_precision_intelligence(df: pd.DataFrame, engine: str) -> pd.DataFrame:
    """Rank available technical evidence; never invent unavailable market/sector/derivatives data."""
    if df is None or df.empty:
        return df
    out = df.copy()
    if "Direction" in out.columns and "TechnicalScore" in out.columns:
        # Score/evidence already produced by scanner_engine (long + short aware).
        out["Engine"] = engine
        out = scanner_engine.rank_scan(out)
        out["QualityRank"] = np.arange(1, len(out) + 1)
        return out
    score = pd.Series(0.0, index=out.index)
    reasons = [[] for _ in range(len(out))]
    def add(mask, points, reason):
        nonlocal score
        valid = mask.fillna(False) if hasattr(mask, "fillna") else pd.Series(mask, index=out.index).fillna(False)
        score.loc[valid] += points
        for i, ok in enumerate(valid.tolist()):
            if ok: reasons[i].append(reason)
    close = pd.to_numeric(out.get("Close"), errors="coerce")
    sma20 = pd.to_numeric(out.get("SMA20"), errors="coerce")
    sma50 = pd.to_numeric(out.get("SMA50"), errors="coerce")
    sma200 = pd.to_numeric(out.get("SMA200"), errors="coerce")
    mom = pd.to_numeric(out.get("MomentumReturnPct", out.get("DayChgPct")), errors="coerce")
    unit = "DMA" if out.get("Timeframe", pd.Series("1d",index=out.index)).eq("1d").all() else "period MA"
    add(close > sma20, 12, f"Above 20-{unit}")
    add((sma50.notna()) & (close > sma50), 14, f"Above 50-{unit}")
    add((sma200.notna()) & (close > sma200), 14, f"Above 200-{unit}")
    add((sma20.notna()) & (sma50.notna()) & (sma20 > sma50), 10, f"20-{unit} above 50-{unit}")
    add(mom > 0, 10, "Positive momentum")
    add(mom >= 2, 6, "Momentum expansion")
    rsi = pd.to_numeric(out.get("RSI14", pd.Series(np.nan, index=out.index)), errors="coerce")
    macd_hist = pd.to_numeric(out.get("MACDHistogram", pd.Series(np.nan, index=out.index)), errors="coerce")
    relvol = pd.to_numeric(out.get("RelativeVolume20", pd.Series(np.nan, index=out.index)), errors="coerce")
    add((rsi >= 50) & (rsi <= 70), 8, "RSI bullish and not overbought")
    add(macd_hist > 0, 8, "Positive MACD histogram")
    add(relvol >= 1.2, 8, "Volume above 20-period baseline")
    risk_pct = ((close - pd.to_numeric(out.get("StopLoss"), errors="coerce")) / close * 100).replace([np.inf,-np.inf],np.nan)
    rr = ((pd.to_numeric(out.get("Target1R"), errors="coerce") - close) / (close - pd.to_numeric(out.get("StopLoss"), errors="coerce"))).replace([np.inf,-np.inf],np.nan)
    add(rr >= 1.5, 14, "Reward/risk at least 1.5")
    add((risk_pct > 0) & (risk_pct <= 5), 8, "Risk distance within 5%")
    # A deterministic 0-100 technical-evidence score, not a probability or win-rate claim.
    out["TechnicalScore"] = score.clip(0,100).round(1)
    out["TechnicalEvidence"] = ["; ".join(x) if x else "Limited technical confirmation" for x in reasons]
    out["Engine"] = engine
    out = out.sort_values(["TechnicalScore", "MomentumReturnPct" if "MomentumReturnPct" in out.columns else "DayChgPct"], ascending=[False,False]).reset_index(drop=True)
    out["QualityRank"] = np.arange(1, len(out)+1)
    return out

def _render_recommendation_centre(module_key: str, candidate_frames: List[pd.DataFrame], setup_type: str) -> None:
    """Legacy recommendation UI is disabled; no API calls are made."""
    st.info("This feature has been retired. Use Watchlist & Price Alerts in the analytics workspace.")
# Customer-facing analytics. No model-selected securities, trade direction, price
# targets, position sizing, forecasts, or recommendation API requests.
def _objective_metrics(frames, symbols, timeframe, cutoff):
    expected = scanner_engine.expected_completed_end(timeframe, cutoff)
    rows, clean_frames = [], {}
    for symbol in sorted(set(symbols)):
        row = {"Symbol": symbol, "Timeframe": timeframe, "Candle end (IST)": "Unavailable",
               "Data status": "Unavailable", "Open": np.nan, "High": np.nan, "Low": np.nan,
               "Close": np.nan, "Volume": np.nan, "Change (%)": np.nan, "SMA 20": np.nan,
               "SMA 50": np.nan, "SMA 200": np.nan, "RSI 14": np.nan, "Body / range (%)": np.nan, "Relative volume 20": np.nan, "Candle range (%)": np.nan}
        frame = frames.get(symbol)
        if frame is not None and not frame.empty and expected is not None:
            try:
                bars = scanner_engine._clean(scanner_engine.completed_bars(frame, timeframe, cutoff))
                bars = bars.replace([np.inf, -np.inf], np.nan).dropna(subset=["Open", "High", "Low", "Close"])
                bars = bars.loc[~bars.index.duplicated(keep="last")].sort_index()
                if bars is not None and not bars.empty:
                    close = bars["Close"].astype(float)
                    stamp = scanner_engine.candle_end_times(bars.index[-1:], timeframe)[0]
                    if stamp <= expected:
                        latest = bars.iloc[-1]
                        row.update({k: float(latest[k]) for k in ("Open", "High", "Low", "Close", "Volume")})
                        span = float(latest["High"] - latest["Low"])
                        if span > 0:
                            row["Body / range (%)"] = abs(float(latest["Close"] - latest["Open"])) / span * 100
                        if float(latest["Low"]) > 0:
                            row["Candle range (%)"] = span / float(latest["Low"]) * 100
                        if len(bars) >= 21:
                            prior_volume = float(bars["Volume"].iloc[-21:-1].mean())
                            if prior_volume > 0:
                                row["Relative volume 20"] = float(latest["Volume"]) / prior_volume
                        row["Candle end (IST)"] = stamp.tz_convert(IST).strftime("%d-%b-%Y %H:%M IST")
                        row["Data status"] = "Latest completed candle" if stamp == expected else "Older candle (stale)"
                        if len(close) > 1 and close.iloc[-2] > 0:
                            row["Change (%)"] = float((close.iloc[-1] / close.iloc[-2] - 1) * 100)
                        for n in (20, 50, 200):
                            if len(close) >= n:
                                row[f"SMA {n}"] = float(close.tail(n).mean())
                        if len(close) >= 15:
                            delta = close.diff()
                            gain = delta.clip(lower=0).ewm(alpha=1/14, adjust=False, min_periods=14).mean().iloc[-1]
                            loss = (-delta.clip(upper=0)).ewm(alpha=1/14, adjust=False, min_periods=14).mean().iloc[-1]
                            row["RSI 14"] = float(100 - 100/(1+gain/loss)) if loss > 0 else (100.0 if gain > 0 else 50.0)
                        clean_frames[symbol] = bars
            except (ValueError, TypeError, KeyError, IndexError, AttributeError):
                logging.getLogger("imt.analytics").exception("Invalid market data for %s", symbol)
        rows.append(row)
    return pd.DataFrame(rows), clean_frames


@st.cache_data(ttl=60, max_entries=32, show_spinner=False)
def _objective_history(symbols, timeframe, boundary):
    # A completed candle boundary, not a forecast. Never read ranked scanner results.
    cutoff = pd.Timestamp(boundary)
    frames = _fetch_paid_timeframe(list(symbols), timeframe, completed_as_of=cutoff, recover_stale=False)
    return _objective_metrics(frames, symbols, timeframe, cutoff)


@st.cache_data(ttl=300, max_entries=4, show_spinner=False)
def _objective_universe_summary(symbols, timeframe, boundary):
    cutoff = pd.Timestamp(boundary)
    parts = []
    for start in range(0, len(symbols), 20):
        batch = tuple(symbols[start:start + 20])
        frames = _fetch_paid_timeframe(list(batch), timeframe, completed_as_of=cutoff, recover_stale=False)
        table, _ = _objective_metrics(frames, batch, timeframe, cutoff)
        parts.append(table)
    return pd.concat(parts, ignore_index=True) if parts else pd.DataFrame()


def _price_condition(row, comparator, threshold):
    if row is None or row.get("Data status") != "Latest completed candle" or threshold <= 0:
        return "Waiting for current completed-candle data" if threshold > 0 else "Enter your own price threshold"
    price = row.get("Close")
    if price is None or not np.isfinite(price):
        return "Price unavailable"
    matched = price >= threshold if comparator == "At or above" else price <= threshold
    return "Condition met" if matched else "Condition not met"


def _render_watchlist_price_alerts(table, key, symbols):
    # Thresholds are supplied exclusively by the current user. Session-only;
    # no admin publication, suggested values, orders, exit calls or push alerts.
    with st.expander("Watchlist & Price Alerts", expanded=False):
        st.caption("Set your own price condition. It is checked against the latest completed candle while this page is open. No trade instruction or background notification is generated.")
        ticker = st.selectbox("Watchlist symbol", symbols, key=f"{key}_alert_symbol")
        comparator = st.radio("Price condition", ["At or above", "At or below"], horizontal=True, key=f"{key}_alert_comparator")
        threshold = st.number_input("Your price threshold (₹; 0 = disabled)", min_value=0.0, value=0.0, step=0.1, key=f"{key}_alert_threshold_{ticker}")
        match = table.loc[table["Symbol"] == ticker]
        row = match.iloc[0] if not match.empty else None
        status = _price_condition(row, comparator, threshold)
        st.info(status)
        if row is not None:
            st.caption(f"{ticker} · {row['Candle end (IST)']} · {row['Data status']}")


def _paid_analytics_access(module_key):
    """Re-check the current user's entitlement on fragment reruns (fail closed)."""
    auth_data = st.session_state.get("imt_firebase_auth")
    token = (auth_data.get("idToken") or auth_data.get("id_token")) if isinstance(auth_data, dict) else getattr(auth_data, "idToken", None)
    if not token:
        return False
    import time as _clock
    cached = st.session_state.get("imt_role_cache") or {}
    data = cached.get("data") if (cached.get("token") == token and cached.get("status") == 200 and _clock.time() - cached.get("ts", 0) < 30) else None
    if data is None:
        try:
            response = requests.get(f"{PAYMENT_API_BASE_URL}/subscription-status", headers={"Authorization": f"Bearer {token}"}, timeout=15)
            response.raise_for_status()
            data = response.json()
            if not isinstance(data, dict):
                return False
            st.session_state["imt_role_cache"] = {"token": token, "ts": _clock.time(), "data": data, "status": 200}
        except (requests.RequestException, ValueError):
            st.session_state.pop("imt_role_cache", None)
            return False
    if data.get("is_admin") is True:
        return True
    sub = (data.get("subscriptions") or {}).get(module_key) or {}
    try:
        expiry = pd.Timestamp(sub.get("expires_at"))
        return bool(sub.get("active") is True and expiry.tzinfo is not None and expiry > pd.Timestamp.now(tz="UTC"))
    except (TypeError, ValueError):
        return False


def render_objective_analytics(key, universe, default_timeframe="1d", historical=False, module_key=None):
    """User-selected universe and optional factual numeric filters, alphabetical output."""
    st.caption("Choose stocks to view completed-candle prices and market changes.")
    whole_universe = bool(module_key and st.checkbox("View all available securities", value=False, key=f"{key}_full_universe"))
    if whole_universe:
        symbols = tuple(sorted(set(universe)))
        st.caption(f"{len(symbols)} securities · first load may take longer.")
    else:
        symbols = tuple(sorted(st.multiselect("Select securities (up to 10)", sorted(set(universe)), default=[], max_selections=10, key=f"{key}_symbols")))
    tfs = ["1d", "1w", "1mo"] if historical else PAID_FNO_TIMEFRAMES
    tf = st.selectbox("Candle timeframe", tfs, index=tfs.index(default_timeframe), key=f"{key}_tf")
    if not symbols:
        st.info("Choose one or more stocks to see market data.")
        return
    filter_metric = st.selectbox("Filter by market value (optional)", ["None", "Close", "Change (%)", "Volume", "RSI 14", "SMA 20", "SMA 50", "SMA 200"], key=f"{key}_filter_metric")
    operator, limit = "At or above", 0.0
    if filter_metric != "None":
        operator = st.radio("Filter condition", ["At or above", "At or below"], horizontal=True, key=f"{key}_filter_op")
        limit = st.number_input("Your filter value", value=0.0, key=f"{key}_filter_value_{filter_metric}")
    show_chart = st.toggle("View price chart", value=historical, key=f"{key}_chart_toggle")
    chart_symbol = st.selectbox("Choose chart stock", list(symbols), key=f"{key}_chart_symbol") if show_chart else symbols[0]

    @st.fragment(run_every=15.0)
    def show_data():
        if module_key is not None and not _paid_analytics_access(module_key):
            st.warning("Subscription access could not be verified. Refresh the page or sign in to continue.")
            return
        now = pd.Timestamp.now(tz=IST)
        boundary = scanner_engine.expected_completed_end(tf, now)
        if boundary is None:
            st.warning("Completed-candle time is unavailable.")
            return
        try:
            if whole_universe:
                table = _objective_universe_summary(symbols, tf, str(boundary))
                bars_by_symbol = {}
                if show_chart:
                    _, bars_by_symbol = _objective_history((chart_symbol,), tf, str(boundary))
            else:
                table, bars_by_symbol = _objective_history(symbols, tf, str(boundary))
        except Exception:
            logging.getLogger("imt.analytics").exception("Market data unavailable")
            st.warning("Market data is temporarily unavailable. No price condition is evaluated.")
            return
        st.caption(f"Expected completed candle: {boundary.strftime('%d-%b-%Y %H:%M IST')}. Data may be delayed. This view refreshes while open.")
        view = table.copy()
        if filter_metric != "None":
            values = pd.to_numeric(view[filter_metric], errors="coerce")
            matches = values.ge(limit) if operator == "At or above" else values.le(limit)
            view = view.loc[matches & view["Data status"].eq("Latest completed candle")]
        from customer_view import project_objective
        _render_customer_cards(project_objective(view), f"{key}_market", download_name=f"{key}_{tf}_market_data.csv")
        st.caption("Selected securities · alphabetical order · market data may be delayed.")
        with st.expander("Market statistics (optional)", expanded=False):
            # This is user-selected factual OHLCV/statistics, not an internal screener explanation.
            factual_cols = [c for c in ("Symbol", "Candle end (IST)", "Data status", "Open", "High", "Low", "Close", "Volume", "Change (%)", "SMA 20", "SMA 50", "SMA 200", "RSI 14") if c in view]
            st.dataframe(view.loc[:, factual_cols], width="stretch", hide_index=True)
            st.download_button("Download market statistics CSV", view.loc[:, factual_cols].to_csv(index=False).encode("utf-8"),
                file_name=f"{key}_{tf}_market_statistics.csv", mime="text/csv", key=f"{key}_statistics_csv")
        _render_watchlist_price_alerts(table, key, list(symbols))
        if show_chart:
            bars = bars_by_symbol.get(chart_symbol)
            if bars is None or bars.empty:
                st.info("Historical bars are unavailable for this symbol.")
            else:
                hist = bars.tail(100).copy()
                chart = go.Figure(data=[go.Candlestick(x=hist.index, open=hist["Open"], high=hist["High"], low=hist["Low"], close=hist["Close"])])
                chart.update_layout(title=f"{chart_symbol} · completed candles", template="plotly_dark" if st.session_state.get("imt_dark", False) else "plotly_white", xaxis_rangeslider_visible=False, height=380)
                st.plotly_chart(chart, theme=None, width="stretch", key=f"{key}_chart")
                history = hist[["Open", "High", "Low", "Close", "Volume"]].copy()
                history.index.name = "Bar timestamp"
                st.dataframe(history.reset_index(), width="stretch", hide_index=True)
                st.download_button("Download historical OHLCV CSV", history.to_csv().encode("utf-8"), file_name=f"{chart_symbol}_{tf}_history.csv", mime="text/csv", key=f"{key}_history_csv")
    show_data()

def run_scheduled_market_rank(tickers, timeframe, cutoff):
    """Same completed NSE candle and official final-session close as the scanner.
    Factual OHLC only, no detector output. Called by the shared worker.
    """
    symbols=tuple(dict.fromkeys(tickers))
    target=scanner_engine.expected_completed_end(timeframe,cutoff)
    frames=_fetch_paid_timeframe(list(symbols),timeframe,completed_as_of=cutoff,recover_stale=False)
    final=_final_display_target(target,timeframe)
    closes=_final_display_daily_closes(symbols,target,cutoff) if final else {}
    rows=[];missing=[]
    for ticker in symbols:
        frame=frames.pop(ticker,None)
        row={"Symbol":ticker,"Timeframe":timeframe,"Candle end (IST)":"Unavailable","Data status":"Unavailable","Open":None,"Close":None}
        if frame is not None and not frame.empty and target is not None:
            # Apply exactly the same boundary, aligned candle start and final
            # daily-close convention as the existing selected-candle display.
            move=_selected_candle_move(frame,timeframe,cutoff,daily_close=closes.get(ticker),ticker=ticker)
            if move!="Unavailable":
                ends=scanner_engine.candle_end_times(scanner_engine._as_ist(frame.index),timeframe)
                bars=scanner_engine._clean(frame.loc[ends==target])
                if len(bars)==1:
                    op=float(bars.iloc[0]["Open"])
                    cl=float(closes[ticker]) if final and ticker in closes else float(bars.iloc[0]["Close"])
                    if np.isfinite(op) and np.isfinite(cl) and op>0 and cl>0:
                        row.update({"Candle end (IST)":target.tz_convert(IST).strftime("%d-%b-%Y %H:%M IST"),
                                    "Data status":"Latest completed candle","Open":op,"Close":cl})
        if row["Data status"]!="Latest completed candle":missing.append(ticker)
        rows.append(row)
    result=pd.DataFrame(rows)
    result.attrs.update(imt_universe_size=len(symbols),imt_missing_or_stale=missing,imt_full_fresh_universe=not missing)
    return result


def run_scheduled_strict_premium_cash(tickers,timeframe,cutoff):
    """Private strict cash screen. All eligible symbols use the same cutoff.
    Retain factual daily closes for the next session's contract reference.
    """
    from premium_candle_rank import cash_observation
    symbols=tuple(dict.fromkeys(tickers))
    target=scanner_engine.expected_completed_end(timeframe,cutoff)
    frames=_fetch_paid_timeframe(list(symbols),timeframe,completed_as_of=cutoff,recover_stale=False)
    stale=set()
    for ticker, frame in frames.items():
        if frame is None or frame.empty or target is None or scanner_engine.candle_end_times(frame.index[-1:],timeframe)[0]!=target:
            stale.add(ticker)
    sector=scanner_engine.sector_context_map(frames,timeframe,cutoff,SECTOR_BY_SYMBOL,skip=stale)
    rows=[];missing=[]
    for ticker in symbols:
        frame=frames.pop(ticker,None)
        try:
            row=cash_observation(frame,timeframe,target,sector.get(ticker)) if target is not None else None
        except Exception:
            logging.getLogger("imt.market_data").exception("Strict cash evidence unavailable for %s",ticker)
            row=None
        if row is None:
            missing.append(ticker)
        else:
            rows.append(dict(Symbol=ticker,Session=str(target.date()),**row))
            if not row.get("TechnicalData"):missing.append(ticker)
    result=pd.DataFrame(rows,columns=["Symbol","Session","Close","PreviousClose","PreviousSession","CashOK","Direction","CashScore","TechnicalData","CashReason"])
    reasons={str(k):int(v) for k,v in result.CashReason.value_counts().items()}
    reasons["no_exact_bar"]=len(symbols)-len(result)
    result.attrs.update(imt_universe_size=len(symbols),imt_missing_or_stale=missing,imt_full_fresh_universe=not missing,imt_cash_reasons=reasons)
    logging.getLogger("imt.market_data").warning("Strict premium cash %s %s: %s",timeframe,target,reasons)
    return result


def _show_market_rank_pending(current):
    target = _scan_candle_label(current.get("target"))
    phase = current.get("phase", "queued")
    if phase in {"error", "unavailable"}:
        st.warning(f"Verified candle data unavailable for {target}. Automatic retry scheduled.")
    elif phase == "running":
        st.info(f"Fetching completed-candle prices for {target}. Ranking is being calculated.")
    elif phase == "restoring":
        st.info(f"Checking saved ranking for {target}.")
    else:
        st.info(f"Ranking queued for {target}. No stock selection is required.")


def _render_ranked_fno_market():
    """Default subscribed market-data view: no manual stock selection needed."""
    from market_data_service import get_service,market_rank_job
    from customer_view import project_market_ranking
    if not _paid_analytics_access("fno_index"):
        st.warning("Subscription access could not be verified.")
        return
    mode=st.radio("Market view",["Intraday","Positional"],horizontal=True,key="ranked_fno_mode")
    timeframes=["5m","10m","15m","30m"] if mode=="Intraday" else ["30m","1h","4h","1d","1w","1mo"]
    tf=st.selectbox("Timeframe",timeframes,index=0 if mode=="Intraday" else 3,key=f"ranked_fno_tf_{mode}")
    tickers=tuple(DEFAULT_FNO_TICKERS)
    service=get_service()
    st.markdown(f"#### F&O Market Movement · {tf}")
    st.caption("All available F&O stocks by observed completed-candle movement. This is the market-data list, not a momentum shortlist. Green = rising, red = falling.")
    refresh=st.button("Refresh ranking",key="ranked_fno_refresh",width="stretch")
    if service is None:
        st.info("Automatic market ranking is temporarily unavailable.")
        return
    job=market_rank_job(tickers,tf)
    changed=st.session_state.get("ranked_fno_job")!=job.key
    st.session_state["ranked_fno_job"]=job.key
    service.request([job],priority=bool(changed or refresh))
    @st.fragment(run_every=5.0)
    def show_rank():
        if not _paid_analytics_access("fno_index"):
            st.warning("Subscription access could not be verified.")
            return
        current=service.read(job)
        frame=current["frame"]
        if frame is None:
            service.request([job],priority=False)
            _show_market_rank_pending(current)
            return
        boundary=current["boundary"]
        latest=boundary==current["target"]
        view=project_market_ranking(frame,boundary=boundary,latest=latest)
        st.caption(f"{len(view)}/{len(tickers)} stocks with verified data · candle {_scan_candle_label(boundary)}")
        if not latest:
            st.warning("Showing the last verified ranking; newer candle is being prepared.")
        if view.empty:
            st.info("No verified completed-candle results yet.")
            return
        _render_customer_cards(view,f"ranked_fno_{tf}",download_name=f"fno_{tf}_market_ranking.csv")
        st.caption("Observed underlying price movement, not an option-premium or predictive model ranking.")
    show_rank()


def render_paid_fno_and_index_tab() -> None:
    if _verified_live_research("fno_index"):
        _private_render_paid_fno_and_index_tab()
        return
    if _render_subscription_gate(module_key="fno_index", title="F&O & Index Analytics",
        subtitle="Rank-wise F&O stocks for each completed-candle timeframe.",
        plans=[("F&O Analytics Monthly", "₹2,000 / month", "Monthly analytics access"),
               ("F&O Analytics 6 Months", "₹4,000 / 6 months", "Six-month analytics access"),
               ("F&O Analytics Annual", "₹6,000 / year", "Annual analytics access")]):
        st.info("Premium Momentum research is not enabled for this account. Market data below is observed cash movement only, not a premium-confirmed stock shortlist.")
        _render_ranked_fno_market()
        if st.toggle("Custom watchlist / index analytics",value=False,key="fno_custom_watchlist"):
            render_objective_analytics("fno_analytics", INDEX_TICKERS + DEFAULT_FNO_TICKERS, module_key="fno_index")
        render_historical_tier_lab("fno_analytics", INDEX_TICKERS + DEFAULT_FNO_TICKERS, "fno_index")


def _read_paid_daily_prepared(service, job, session_key, *, module_key, priority=False):
    """Read exact-settings results; the shared worker handles all scans."""
    service.request([job], priority=priority)
    view = service.read(job)
    frame = view["frame"]
    # Replace the previous selection even when this one has no prepared result.
    st.session_state[session_key] = _refresh_result_status(frame) if frame is not None else None
    shown = (view["boundary"], view["saved"], view["target"])

    @st.fragment(run_every=5.0)
    def status():
        if not _verified_live_research(module_key):
            st.rerun()
        current = service.read(job)
        state = _prepared_scan_state(current)
        st.caption(state)
        if (current["boundary"], current["saved"], current["target"]) != shown:
            st.rerun()
    status()
    if frame is not None:
        coverage = _coverage_notice(frame)
        if coverage:
            st.caption(coverage)
    return st.session_state[session_key]


def render_paid_swing_trading_tab() -> None:
    if _verified_live_research("swing"):
        _private_render_paid_swing_trading_tab()
        return
    if _render_subscription_gate(module_key="swing", title="Price Trend Analytics",
        subtitle="User-selected securities and descriptive price and moving-average statistics.",
        plans=[("Price Trend Monthly", "₹1,000 / month", "Monthly analytics access"),
               ("Price Trend 6 Months", "₹3,000 / 6 months", "Six-month analytics access"),
               ("Price Trend Annual", "₹5,000 / year", "Annual analytics access")]):
        st.info("Premium Momentum research is not enabled for this account. Market data below is observed cash movement only, not a premium-confirmed stock shortlist.")
        st.caption("Choose securities to explore market data with your active subscription.")
        render_objective_analytics("trend_analytics", SWING_CANDIDATE_TICKERS, historical=True, module_key="swing")
        render_historical_tier_lab("trend_analytics", SWING_CANDIDATE_TICKERS, "swing")


def _render_ranked_investment_market():
    """Full-universe factual selected-candle movement; no research access bypass."""
    from market_data_service import get_service,market_rank_job
    from customer_view import project_market_ranking
    if not _paid_analytics_access("investment"):
        st.warning("Subscription access could not be verified.")
        return
    tf=st.selectbox("Timeframe",["1d","1w","1mo"],index=0,key="ranked_investment_tf")
    tickers=tuple(INVESTMENT_CANDIDATE_TICKERS)
    st.markdown(f"#### Ranked Investment Stocks · {tf}")
    st.caption("All available long-term universe stocks · observed completed-candle movement, not a predictive ranking.")
    service=get_service()
    refresh=st.button("Refresh ranking",key="ranked_investment_refresh",width="stretch")
    if service is None:
        st.info("Automatic market ranking is temporarily unavailable.")
        return
    job=market_rank_job(tickers,tf)
    changed=st.session_state.get("ranked_investment_job")!=job.key
    st.session_state["ranked_investment_job"]=job.key
    service.request([job],priority=bool(changed or refresh))
    @st.fragment(run_every=5.0)
    def show_rank():
        if not _paid_analytics_access("investment"):
            st.warning("Subscription access could not be verified.")
            return
        current=service.read(job)
        frame=current["frame"]
        if frame is None:
            service.request([job],priority=False)
            _show_market_rank_pending(current)
            return
        boundary=current["boundary"]
        latest=boundary==current["target"]
        view=project_market_ranking(frame,boundary=boundary,latest=latest)
        st.caption(f"{len(view)}/{len(tickers)} stocks with verified data · candle {_scan_candle_label(boundary)}")
        if not latest:
            st.warning("Showing last verified ranking; newer candle is being prepared.")
        if view.empty:
            st.info("No verified completed-candle results yet.")
            return
        _render_customer_cards(view,f"ranked_investment_{tf}",download_name=f"investment_{tf}_market_ranking.csv")
    show_rank()


def render_paid_investment_tab() -> None:
    if _verified_live_research("investment"):
        _private_render_paid_investment_tab()
        return
    if _render_subscription_gate(module_key="investment", title="Long-Term Market Analytics",
        subtitle="Ranked long-term securities by completed daily, weekly or monthly candle movement.",
        plans=[("Long-Term Analytics Annual", "₹5,000 / year", "Annual analytics access")]):
        st.info("Premium Momentum research is not enabled for this account. Market data below is observed cash movement only, not a premium-confirmed stock shortlist.")
        _render_ranked_investment_market()
        if st.toggle("Custom watchlist / market analytics",value=False,key="investment_custom_watchlist"):
            render_objective_analytics("long_term_analytics", INVESTMENT_CANDIDATE_TICKERS, default_timeframe="1w", historical=True, module_key="investment")
        render_historical_tier_lab("long_term_analytics", INVESTMENT_CANDIDATE_TICKERS, "investment")


def _verified_role_data():
    auth_data = st.session_state.get("imt_firebase_auth")
    token = (auth_data.get("idToken") or auth_data.get("id_token")) if isinstance(auth_data, dict) else getattr(auth_data, "idToken", None)
    if not token:
        return {}
    import time as _clock
    cache = st.session_state.get("imt_role_cache") or {}
    data = cache.get("data") if cache.get("token") == token and cache.get("status") == 200 and _clock.time() - cache.get("ts", 0) < 30 else None
    if not isinstance(data, dict):
        try:
            res = requests.get(f"{PAYMENT_API_BASE_URL}/subscription-status", headers={"Authorization": f"Bearer {token}"}, timeout=10)
            res.raise_for_status()
            data = res.json()
            if not isinstance(data, dict):
                return {}
            st.session_state["imt_role_cache"] = {"token": token, "ts": _clock.time(), "data": data, "status": 200}
        except (requests.RequestException, ValueError):
            st.session_state.pop("imt_role_cache", None)
            return {}
    return data


def _verified_private_admin():
    return _verified_role_data().get("is_admin") is True


def _live_research_entitled(data, module_key, now=None):
    """The API must explicitly enable subscriber research AND the module must be active."""
    if not isinstance(data, dict):
        return False
    if data.get("is_admin") is True:
        return True
    if module_key not in ("fno_index", "swing", "investment") or data.get("subscriber_live_research_enabled") is not True:
        return False
    sub = (data.get("subscriptions") or {}).get(module_key) or {}
    try:
        expiry = pd.Timestamp(sub.get("expires_at"))
        now = pd.Timestamp.now(tz="UTC") if now is None else pd.Timestamp(now)
        return bool(sub.get("active") is True and expiry.tzinfo is not None and expiry > now)
    except (ValueError, TypeError, OverflowError):
        return False


def _verified_live_research(module_key):
    return _live_research_entitled(_verified_role_data(), module_key)


def _subscriber_research_projection(df, *, snapshot=False):
    """The customer's server-side allowlist; never render internal model attributes."""
    from customer_view import project_shortlist
    return project_shortlist(df, snapshot=snapshot)


def _render_customer_cards(view, key, *, download_name=None, search=True):
    """A responsive, paginated view with an identical safe CSV projection."""
    from customer_view import cards_html
    if view is None or view.empty:
        st.info("No stocks to display yet.")
        return
    shown = view
    if search and len(view) > 8:
        query = st.text_input("Find a stock", placeholder="Search by symbol", key=f"{key}_customer_search").strip()
        if query:
            shown = view.loc[view["Stock"].str.contains(query, case=False, regex=False, na=False)]
        move_col = next((c for c in ("Candle move (%)", "Close change (%)") if c in shown), None)
        if move_col:
            movement = st.radio("Price movement", ["All", "Rising", "Falling"], horizontal=True, key=f"{key}_customer_movement")
            moves = pd.to_numeric(shown[move_col], errors="coerce")
            if movement == "Rising":
                shown = shown.loc[moves.gt(0)]
            elif movement == "Falling":
                shown = shown.loc[moves.lt(0)]
    st.caption(f"{len(shown)} of {len(view)} stocks shown")
    if shown.empty:
        st.info("No stocks match your selection.")
        return
    page_size = 12
    pages = max(1, (len(shown) + page_size - 1) // page_size)
    page = 1
    if pages > 1:
        page_key = f"{key}_customer_page"
        if st.session_state.get(page_key, 1) not in range(1, pages + 1):
            st.session_state[page_key] = 1
        page = st.selectbox("Page", list(range(1, pages + 1)), format_func=lambda n:f"{n} of {pages}", key=page_key)
    cards = shown.iloc[(page-1)*page_size:page*page_size]
    st.markdown(cards_html(cards, dark=st.session_state.get("imt_dark", False)), unsafe_allow_html=True)
    if download_name:
        st.download_button("Download filtered stocks (CSV)", shown.to_csv(index=False).encode("utf-8"),
            file_name=download_name, mime="text/csv", key=f"{key}_customer_csv")


def _render_subscriber_research_table(df, key, module_key):
    if not _verified_live_research(module_key):
        st.warning("Research access could not be verified.")
        return
    view = _subscriber_research_projection(_scanner_display_df(df))
    if "ForwardRankScore" in df.columns:
        st.caption("Priority order · #1 is first. Experimental timeframe follow-through research; not a guarantee of the next move. Filters preserve rank.")
    elif "CombinedRankScore" in df.columns:
        st.caption("Priority order · #1 is first. Experimental combined research ranking uses timeframe and daily evidence; filters preserve rank.")
    else:
        st.caption("Priority order · #1 is first. Original ranking; combined research will appear at the next verified scan.")
    if key == "fno_setups":
        st.caption("F&O underlying stocks · option premium, strike, expiry and contract liquidity are not verified by this list.")
    _render_customer_cards(view, key, download_name=f"{key}_stock_list.csv")
    st.caption("Market observations only. Data may be delayed. Not a buy/sell recommendation; market investments involve risk.")


def _render_research_price_tools(key, universe, module_key):
    if _verified_private_admin():
        return
    if not _verified_live_research(module_key):
        return
    if st.toggle("Watchlist & Price Alerts / custom market filters", value=False, key=f"{key}_research_price_tools"):
        render_objective_analytics(f"{key}_research_watch", universe, module_key=module_key)


def _historical_tier_rows(frames, symbols, timeframe, cutoff):
    """Classify a user-selected past candle with the original detector; no future bars or trade-plan fields."""
    expected = scanner_engine.expected_completed_end(timeframe, cutoff)
    clean = {}
    for ticker in symbols:
        frame = frames.get(ticker)
        if frame is None or frame.empty:
            continue
        bars = scanner_engine._clean(scanner_engine.completed_bars(frame, timeframe, cutoff))
        if len(bars) and scanner_engine.candle_end_times(bars.index[-1:], timeframe)[0] == expected:
            clean[ticker] = bars
    context = scanner_engine.sector_context_map(clean, timeframe, cutoff, SECTOR_BY_SYMBOL)
    rows = []
    for ticker in sorted(set(symbols)):
        bars = clean.get(ticker)
        row = {"Symbol": ticker, "Candle end (IST)": str(expected), "Classification": "Data unavailable", "Tier": None,
               "Observed pattern": "", "Historical close": None, "Body / range (%)": None,
               "Relative volume": None, "RSI 14": None, "Sector context": "Unavailable"}
        if bars is not None and len(bars) >= scanner_engine.MIN_BARS:
            last = bars.iloc[-1]
            row["Historical close"] = float(last["Close"])
            row["Sector context"] = "Selected peers available" if ticker in context else "Unavailable"
            row["Classification"] = "No detected pattern"
            ev = scanner_engine.evaluate(bars, timeframe, sector_ctx=context.get(ticker))
            if ev is not None:
                row.update({"Classification": "Pattern detected", "Tier": int(ev["PremiumTier"]),
                            "Observed pattern": ev.get("EntryPattern") or ev.get("CandleSetup") or "Other detected pattern",
                            "Body / range (%)": ev.get("BodyRatioPct"), "Relative volume": ev.get("RelativeVolume20"), "RSI 14": ev.get("RSI14")})
        rows.append(row)
    return pd.DataFrame(rows)

@st.cache_data(ttl=600, max_entries=8, show_spinner=False)
def _load_historical_tier_rows(symbols, timeframe, cutoff_text):
    cutoff = pd.Timestamp(cutoff_text)
    periods = {"1d": "2y", "1w": "5y", "1mo": "10y"}
    interval = "1wk" if timeframe == "1w" else timeframe
    frames = fetch_batch_ohlcv(list(symbols), interval, periods[timeframe])
    return _historical_tier_rows(frames, symbols, timeframe, cutoff)


def render_historical_tier_lab(key, universe, module_key):
    if not _paid_analytics_access(module_key):
        return
    admin = _verified_private_admin()
    with st.expander("Historical Tier Pattern Lab (Tier 0–3)" if admin else "Historical Pattern Review", expanded=False):
        if admin:
            st.caption("Review your selected securities on a past date using the original candle-pattern detector. Tier numbers describe the model's historical categories, not a recommendation or probability. Sector context depends on selected peers; this is not a replay of the full live ranking. A 30-day separation is a product precaution, not a SEBI exemption.")
        else:
            st.caption("Review historical market observations for stocks you select, at least 30 days in the past.")
        last_day = (pd.Timestamp.now(tz=IST) - pd.Timedelta(days=30)).date()
        chosen = st.multiselect("Choose historical securities (up to 10)", sorted(set(universe)), default=[], max_selections=10, key=f"{key}_lab_symbols")
        tf = st.selectbox("Historical timeframe", ["1d", "1w", "1mo"], key=f"{key}_lab_tf")
        date = st.date_input("Historical reference date", value=last_day, max_value=last_day, key=f"{key}_lab_date")
        tiers = st.multiselect("Display historical pattern categories", [0, 1, 2, 3], default=[0, 1, 2, 3], key=f"{key}_lab_tiers") if admin else [0, 1, 2, 3]
        if not chosen or date is None or date > last_day:
            st.info("Select securities and a date at least 30 days in the past.")
            return
        if st.button("Analyse historical candle", key=f"{key}_lab_run"):
            st.session_state[f"{key}_lab_selection"] = (tuple(sorted(chosen)), tf, str(date))
        selection = (tuple(sorted(chosen)), tf, str(date))
        if st.session_state.get(f"{key}_lab_selection") != selection:
            return
        if not _paid_analytics_access(module_key):
            st.warning("Active subscription required.")
            return
        try:
            cutoff = pd.Timestamp(date, tz=IST) + pd.Timedelta(hours=23, minutes=59)
            with st.spinner("Calculating historical pattern classifications…"):
                table = _load_historical_tier_rows(selection[0], tf, str(cutoff))
            shown = table[table["Tier"].isna() | table["Tier"].isin(tiers)].copy() if admin else table
            if admin:
                st.dataframe(shown, hide_index=True, width="stretch")
                st.caption("Alphabetical observations. Missing data and no detected pattern are not Tier 0. No targets, stop-loss, buy/sell or live rankings are displayed.")
            else:
                from customer_view import project_historical
                st.dataframe(project_historical(shown), hide_index=True, width="stretch")
                st.caption("Historical observations only; not trade instructions.")
        except Exception:
            logging.getLogger("imt.analytics").exception("Historical tier analysis failed")
            st.warning("Historical candle data is unavailable for this selection.")

def _render_first_candle_momentum(tickers, module_key=None) -> None:
    """Shared, tick-based research view. Existing verified research permission is mandatory."""
    def authorized():
        return _verified_private_admin() or (module_key=="fno_index" and _verified_live_research(module_key))
    if not authorized():
        return
    from first_candle_momentum import MONITOR
    from customer_view import project_momentum_windows, momentum_cards_html, project_option_windows, option_cards_html
    import time as clock
    prefix="fno_momentum_window" if module_key else "admin_momentum_window"
    @st.fragment(run_every=5.0)
    def first_candle_panel():
        if not authorized():
            st.rerun()
            return
        admin=_verified_private_admin()
        st.subheader("Option Momentum · F&O Stocks" if module_key=="fno_index" else "Fresh Momentum · F&O Stocks")
        now=clock.time()
        connected=live_feed.momentum_connected()
        rows,coverage=MONITOR.snapshot(tickers,now,connected)
        if not live_feed.is_market_open():
            st.caption("Market closed. No fresh live observations.")
        elif not connected:
            st.warning("Live trade data interrupted. No verified option or cash shortlist; review any existing observation independently.")
        else:
            observations=MONITOR.window_snapshot(tickers,now,connected)
            public=project_momentum_windows(observations)
            st.caption(f"Fresh underlying data: {coverage}/{len(tickers)} stocks · updates every 5 seconds")
            choice=st.radio("Observed direction",["All","Rising","Falling"],horizontal=True,key=f"{prefix}_direction")
            if choice!="All":public=public.loc[public["Observed direction"].eq(choice)]
            dark=st.session_state.get("imt_dark",False)
            if module_key=="fno_index":
                from option_momentum import PILOT
                _,option_rows=PILOT.snapshot(now,connected)
                option_ready,quoted,requested=PILOT.coverage(now,connected)
                if not option_ready or not quoted:
                    st.warning("Fresh option quote coverage unavailable. No option confirmation unless verified data returns.")
                else:
                    st.caption(f"Fresh two-sided option quotes: {quoted}/{requested} tracked contracts")
                options=project_option_windows(option_rows,observations,tickers,now)
                if not option_ready or not quoted:
                    options=options.loc[~options["Stage"].isin(["Fresh","Tracking","20-minute review"])]
                if choice!="All":options=options.loc[options["Observed direction"].eq(choice)]
                option_fresh=options.loc[options["Stage"].eq("Fresh")]
                option_tracking=options.loc[options["Stage"].isin(["Tracking","20-minute review"])]
                option_reviews=options.loc[~options["Stage"].isin(["Fresh","Tracking"])]
                st.caption("Observed stock-option premium momentum · limited live contract coverage. Ranking is not a predicted return.")
                if not option_reviews.empty:
                    st.markdown("#### Momentum Review Alerts")
                    for _,alert in option_reviews.iterrows():
                        label=f"{alert['Stock']} · {alert['Stage']} · {alert['Review at (IST)']} IST"
                        if alert["Stage"]=="Cash milestone review":st.success(label)
                        elif alert["Stage"] in ("Premium weakening","Option liquidity weakened","Data interrupted","Cash momentum weakened","Cash liquidity weakened","Cash momentum stalled"):st.warning(label)
                        else:st.info(label)
                st.markdown("#### Fresh option momentum")
                if option_fresh.empty:
                    if option_ready and quoted:st.info("No verified fresh option momentum within current quote coverage.")
                else:
                    st.caption(f"{len(option_fresh)} confirmed observations · priority order")
                    all_options=st.checkbox("Show all confirmed stocks",key=f"{prefix}_options_all") if len(option_fresh)>12 else False
                    st.markdown(option_cards_html(option_fresh if all_options else option_fresh.head(12),dark=dark),unsafe_allow_html=True)
                st.markdown("#### Active observation windows")
                if option_tracking.empty:st.caption("No active verified option observations.")
                else:st.markdown(option_cards_html(option_tracking,dark=dark),unsafe_allow_html=True)
                st.caption("20-minute review · 30-minute window end · earlier review on detected weakening, cash milestone or data interruption. Premium quotes are observations, not fills or guaranteed returns.")
                # Cash-only research remains available, but never mingles with the
                # actual option-confirmed list or its ranking.
            from contextlib import nullcontext
            with (st.expander("Underlying cash observations (separate from option confirmation)",expanded=False) if module_key=="fno_index" else nullcontext()):
                fresh=public.loc[public["Stage"].eq("Fresh")]
                tracking=public.loc[public["Stage"].isin(["Tracking","20-minute review"])]
                ended=public.loc[~public["Stage"].isin(["Fresh","Tracking","20-minute review"])]
                # Read-only on-screen alerts. Alert values are from the projected,
                # safe observations; no automatic order or inferred option P&L.
                alerts=public.loc[public["Stage"].isin(["20-minute review","Momentum weakened","Liquidity weakened","Data interrupted","Window ended","Milestone reached","Momentum stalled"])]
                if not alerts.empty:
                    st.markdown("#### Underlying momentum review")
                    for _,alert in alerts.iterrows():
                        # Cash moves only; flag observed state, not a trade recommendation.
                        msg=f"{alert['Stock']} · {alert['Stage']} · {alert['Alert at (IST)']} IST · cash move {alert['Cash move (%)']:+.2f}%"
                        if alert["Stage"]=="Milestone reached":
                            st.success(msg)
                        elif alert["Stage"] in ("Momentum weakened","Momentum stalled","Liquidity weakened","Data interrupted"):
                            st.warning(msg)
                        else:
                            st.info(msg)
                if fresh.empty:
                    st.info("No fresh momentum observation right now. Older moves are not new opportunities.")
                else:
                    st.caption(f"{len(fresh)} fresh observations · priority order")
                    show_all=st.checkbox("Show all fresh stocks",key=f"{prefix}_all") if len(fresh)>12 else False
                    st.markdown(momentum_cards_html(fresh if show_all else fresh.head(12),dark=dark),unsafe_allow_html=True)
                st.markdown("#### 20–30 minute observation window")
                st.caption("Exit review at 20 minutes · observation ends at 30 minutes. Weak or stalled momentum and an observed move milestone may trigger an earlier review.")
                if tracking.empty:
                    st.caption("No ongoing observations.")
                else:
                    st.markdown(momentum_cards_html(tracking,dark=dark),unsafe_allow_html=True)
                if not ended.empty:
                    st.markdown("#### Recently ended observations")
                    st.markdown(momentum_cards_html(ended,dark=dark),unsafe_allow_html=True)
                st.caption("Underlying cash moves only. Option strike, expiry, premium and contract liquidity are not verified here. Sampled live trades may be delayed; no trade instruction or guaranteed move.")
        if admin:
            with st.expander("Option premium research · private",expanded=False):
                from option_momentum import PILOT
                option_status,option_rows=PILOT.snapshot(now,connected)
                st.caption(option_status)
                st.caption("Real observed NFO quotes where available. Experimental ATM/near-ITM contract checks; not a recommendation, actual entry, option P&L or FII/DII identity. Limited subscription coverage.")
                if option_rows:
                    st.dataframe(pd.DataFrame(option_rows),width="stretch",hide_index=True)
                else:
                    st.info("No verified live option observations in the pilot.")
            with st.expander("Internal momentum research",expanded=False):
                st.caption("Solid completed 1m, developing 5m and liquidity checks. Sampled trades/volume, not official OHLCV. No simulated option fills.")
                if rows:
                    st.dataframe(pd.DataFrame(rows),width="stretch",hide_index=True)
                active=MONITOR.window_snapshot(tickers,now,connected)
                hist=MONITOR.window_history(tickers)
                if active:
                    research_active=pd.DataFrame(active)
                    # Alternate institutional-style context ranking is shadow-only.
                    # Customer ranking, eligibility, exit review and entitlements are unchanged.
                    research_active["Baseline order"]=range(1,len(research_active)+1)
                    fresh_research=research_active.loc[research_active["Stage"].eq("Fresh")].sort_values(
                        ["Shadow context score","Baseline order"],ascending=[False,True])
                    if not fresh_research.empty:
                        fresh_research=fresh_research.copy()
                        fresh_research["Shadow rank"]=range(1,len(fresh_research)+1)
                        st.caption("Shadow rank: observable F&O peer strength and persistent displayed cash depth. Experimental; not FII/DII identity or option-contract liquidity.")
                        st.dataframe(fresh_research,width="stretch",hide_index=True)
                    st.dataframe(research_active,width="stretch",hide_index=True)
                if hist:
                    research=pd.DataFrame(hist)
                    st.dataframe(research.tail(100),width="stretch",hide_index=True)
                    st.download_button("Download research outcomes CSV",research.to_csv(index=False).encode("utf-8"),
                        file_name="underlying_momentum_observations.csv",mime="text/csv",key=f"{prefix}_research_csv")
                else:
                    st.caption("Completed observations will appear here during this server session.")
    first_candle_panel()


def _private_render_daily_scanner_tab() -> None:
    if not _verified_private_admin():
        st.warning("Verified administrator access required.")
        return
    st.caption("Private administrator research workspace; not published to subscribers.")
    now_ist = datetime.now(IST)

    if "daily_scan_results" not in st.session_state:
        st.session_state["daily_scan_results"] = {}

    st.markdown("### Daily Live Scanner")
    st.caption("Select a timeframe. Results update automatically.")

    # ONE TIMEFRAME SELECTOR
    timeframe_labels = {
        "Monthly": "1mo",
        "Weekly": "1w",
        "Daily": "1d",
        "30 Minutes": "30m",
        "5 Minutes": "5m",
    }

    selected_label = st.selectbox(
        "Timeframe",
        options=list(timeframe_labels.keys()),
        index=2,
        key="daily_timeframe_selector",
    )

    selected_tf = timeframe_labels[selected_label]
    _render_premium_reference_ranking(tuple(DEFAULT_FNO_TICKERS), selected_tf, module_key="fno_index")
    st.caption("Separate underlying-only scanner below; its results are not premium-confirmed.")

    with st.expander("Scanner settings", expanded=False):
        c1, c2, c3 = st.columns([2, 1.3, 1.3])

        with c1:
            max_tickers = st.slider(
                "Tickers to scan (lower = faster)",
                min_value=10,
                max_value=len(DEFAULT_FNO_TICKERS),
                value=min(60, len(DEFAULT_FNO_TICKERS)),
                step=10,
                key="daily_max_tickers",
            )

        with c2:
            latest_only = st.checkbox(
                "Latest bar / live intraday only",
                value=True,
                key="daily_latest_only",
            )

        with c3:
            include_fallback = st.checkbox(
                "Fallback when market closed",
                value=True,
                key="daily_fallback",
            )

    selected_tickers = tuple(DEFAULT_FNO_TICKERS[:max_tickers])
    if selected_tf == "5m" and latest_only:
        _render_first_candle_momentum(selected_tickers)

    from market_data_service import get_service, daily_job
    service = get_service()
    if service is None:
        st.error("Automatic scanner is not running. Check Render startup logs.")
        return
    job = daily_job(selected_tickers, selected_tf, latest_only, include_fallback)
    changed = st.session_state.get("imt_daily_auto_selection") != job.key
    st.session_state["imt_daily_auto_selection"] = job.key
    clicked = st.button("Scan", type="primary", key="daily_manual_after_hours", width="stretch")
    # Optional action prioritizes the same automatic job. No duplicate browser scan.
    service.request([job], priority=bool(changed or clicked))
    view = service.read(job)
    # The shared worker automatically prepares this exact selection on a cache miss.
    # The page reads storage only, and never starts a second synchronous scan.
    shown = (view["boundary"], view["saved"], view["target"], view.get("paused"))
    @st.fragment(run_every=5.0)
    def daily_status():
        if not _verified_private_admin():
            st.rerun()
        current = service.read(job)
        state = _prepared_scan_state(current)
        if current.get("frame") is None and selected_tf == "1d":
            phase = current.get("phase")
            state = {
                "running": "Updating daily closing data…",
                "unavailable": "Closing data unavailable · retrying automatically",
                "error": "Daily update interrupted · retrying automatically",
                "queued": "Daily update queued…",
                "restoring": "Checking saved daily results…",
            }.get(phase, state)
        st.caption(state)
        if (current["boundary"], current["saved"], current["target"], current.get("paused")) != shown:
            st.rerun()
    daily_status()
    df_view = view["frame"]
    if df_view is None:
        return
    if latest_only and not include_fallback and selected_tf in {"5m", "30m"}:
        if pd.Timestamp(view["boundary"]).date() != now_ist.date():
            df_view = df_view.iloc[:0].copy()
    coverage = _coverage_notice(df_view)
    if coverage:
        st.caption(coverage)

    # RESULTS FROM THE SAME SELECTED TIMEFRAME
    total_sigs = len(df_view)

    breakout_cnt = (
        int(df_view["StructPos"].isin(["BreakoutAboveConsol", "BreakdownBelowConsol"]).sum())
        if total_sigs else 0
    )

    avg_risk = (
        float(df_view["RiskPct"].mean())
        if total_sigs else 0.0
    )

    unique_stocks = (
        int(df_view["Ticker"].nunique())
        if total_sigs else 0
    )

    st.markdown(
        '<div class="imt-scan-metrics">'
        f'<div><span>Signals</span><strong>{total_sigs}</strong></div>'
        f'<div><span>Stocks</span><strong>{unique_stocks}</strong></div>'
        f'<div><span>Breakouts</span><strong>{breakout_cnt}</strong></div>'
        f'<div><span>Avg. risk</span><strong>{avg_risk:.2f}%</strong></div>'
        '</div>', unsafe_allow_html=True,
    )

    if df_view.empty:
        st.warning(
            f"No matching signals found on {selected_label} timeframe."
        )
        return

    st.subheader(f"{selected_label} Scanner Results")
    st.markdown(
        "<style>div[data-testid='stDataFrame']{margin-top:1.6rem;}</style>",
        unsafe_allow_html=True,
    )

    # Compact view by default: the full table has 17 columns and scrolls sideways on a phone.
    show_all_cols = st.checkbox(
        "Show all columns", value=False, key=f"daily_show_all_{selected_tf}"
    )
    if show_all_cols:
        table_df = df_view
        table_cfg = None
    else:
        compact_cols = [c for c in ("Ticker", "AccelerationMode", "AccelerationSignalIST", "AccelerationLocalRVOL", "PremiumTier", "MomentumSpike", "Pattern", "Close", "StopLoss", "Target1R", "Grade")
                        if c in df_view.columns]
        table_df = df_view[compact_cols].copy()
        table_df["Ticker"] = table_df["Ticker"].astype(str).str.replace(".NS", "", regex=False)
        table_cfg = {
            c: st.column_config.NumberColumn(c, format="%.2f")
            for c in ("Close", "StopLoss", "Target1R") if c in table_df.columns
        }
        if "Timestamp" in df_view.columns and df_view["Timestamp"].nunique() == 1:
            st.caption(f"Signal bar: {df_view['Timestamp'].iloc[0]}")

    # Fit every row so the table does not trap page scrolling on a phone.
    st.dataframe(
        _hide_data_as_of_columns(table_df),
        width='stretch',
        hide_index=True,
        column_config=table_cfg,
        height=min(38 + 35 * (len(table_df) + 1), 640),
    )

    st.download_button(
        f"Download {selected_label} Signals CSV",
        _hide_data_as_of_columns(df_view).to_csv(index=False).encode("utf-8"),
        file_name=f"daily_scanner_{selected_tf}_signals.csv",
        mime="text/csv",
        key=f"daily_download_{selected_tf}",
        on_click="ignore",
    )

    # REAL-TIME STOCK CHART
    st.markdown("---")
    st.markdown("#### Real-Time Shortlisted Stock Chart")

    shortlisted_options = [
        f"{r['Ticker']} — {r['Pattern']} (Close ₹{r['Close']})"
        for _, r in df_view.iterrows()
    ]

    picked_idx = st.selectbox(
        "Select shortlisted stock",
        options=list(range(len(shortlisted_options))),
        format_func=lambda i: shortlisted_options[i],
        key=f"rt_chart_pick_{selected_tf}",
    )

    picked_row = df_view.iloc[picked_idx]

    rt_interval_default = (
        "5m" if selected_tf in {"5m", "30m"} else "15m"
    )

    rt_period_default = (
        "5d" if selected_tf in {"5m", "30m"} else "1mo"
    )

    chart_intervals = ["1m", "5m", "15m", "30m", "1h", "1d"]
    chart_periods = ["1d", "5d", "1mo", "3mo", "6mo", "1y"]

    c_int, c_per = st.columns(2)

    with c_int:
        rt_interval = st.selectbox(
            "Real-time chart interval",
            options=chart_intervals,
            index=chart_intervals.index(rt_interval_default),
            key=f"rt_interval_{selected_tf}",
        )

    with c_per:
        rt_period = st.selectbox(
            "Real-time lookback window",
            options=chart_periods,
            index=chart_periods.index(rt_period_default),
            key=f"rt_period_{selected_tf}",
        )

    if st.toggle("Show stock chart", value=False, key=f"daily_chart_visible_{selected_tf}"):
        render_realtime_stock_chart(key_prefix="scanner",
            ticker=str(picked_row["Ticker"]),
            interval=rt_interval,
            period=rt_period,
            stop_loss=picked_row.get("StopLoss"),
            target_1r=picked_row.get("Target1R"),
            target_2r=picked_row.get("Target2R"),
        )


def _render_institutional_shadow(df):
    """Admin only. Never show private formula/attributes in subscriber projections."""
    if not _verified_private_admin() or df is None:
        return
    q = df.attrs.get("imt_institutional_shadow")
    with st.expander("Institutional-style quant research (experimental)"):
        if not isinstance(q, dict):
            st.info("Research results will appear after the next verified scheduled scan.")
            return
        expected = scanner_engine.expected_completed_end(q.get("timeframe"), pd.Timestamp.now(tz=IST))
        try:
            fresh = expected is not None and pd.Timestamp(q.get("boundary")) == expected
        except (TypeError, ValueError):
            fresh = False
        st.caption(f"{q['timeframe']} · {q['boundary']} · {'current completed boundary' if fresh else 'older / unverified boundary'} · {q['evaluated']}/{q['universe']} evaluated")
        st.caption("Independent research detail. Follow-through ranking preserves original entry eligibility and first-candle priority; tiers break score ties. Price/volume proxies are not FII/DII trades, actual turnover, option liquidity or guaranteed returns.")
        if "ForwardRankScore" in df.columns:
            st.caption("Forward evidence: completed-candle structure plus matured comparable windows. Targets are experimental underlying excursion thresholds; analog frequencies are descriptive, not calibrated future probabilities or option returns.")
        if q.get("mode") == "investment":
            st.caption("Price-only risk-adjusted momentum, volatility, drawdown and liquidity. No fundamental quality/value or confirmed corporate-action adjustment; minimum 10 eligible stocks.")
        if not q.get("rows"):
            st.info("No qualifying observations or insufficient verified history.")
            return
        st.dataframe(pd.DataFrame(q["rows"]).set_index("rank"), width="stretch")


def _render_premium_reference_ranking(tickers, timeframe, *, module_key="fno_index"):
    """Default strict F&O research shortlist; no contract, score or internals."""
    from premium_candle_rank import PREMIUM_CANDLES, SUPPORTED
    from market_data_service import get_service,strict_premium_cash_job
    if not _verified_live_research(module_key):
        return
    tickers=tuple(t for t in dict.fromkeys(tickers) if t in DEFAULT_FNO_TICKERS)
    if not tickers:
        st.info("No listed F&O securities in this universe; option confirmation is not available.")
        return
    if timeframe not in SUPPORTED:
        st.info("Premium-confirmed research is available through daily candles. Weekly/monthly cash research is separate; no contract-roll candle is invented.")
        return
    service=get_service()
    st.markdown(f"#### Momentum Stock Shortlist · {timeframe}")
    if service is None:
        st.info("Verified momentum screening is temporarily unavailable.")
        return
    jobs=[strict_premium_cash_job(DEFAULT_FNO_TICKERS,tf) for tf in dict.fromkeys(("1d",timeframe))]
    selected=tuple(j.key for j in jobs)
    selection_key=f"strict_premium_selection_{module_key}"
    changed=st.session_state.get(selection_key)!=selected
    st.session_state[selection_key]=selected
    service.request(jobs,priority=changed)
    PREMIUM_CANDLES.request(timeframe)
    @st.fragment(run_every=5.0)
    def premium_rank():
        if not _verified_live_research(module_key):
            st.rerun()
            return
        PREMIUM_CANDLES.request(timeframe)
        target, frame, status = PREMIUM_CANDLES.snapshot(timeframe,tickers,pd.Timestamp.now(tz=IST))
        import nse_calendar as nse
        review=timeframe!="1d" and not nse.is_market_open(pd.Timestamp.now(tz=IST))
        st.caption(f"Completed candle: {_scan_candle_label(target)}" + (" · Closed-session review, not a live signal." if review else ""))
        if status is None:
            st.info("No timely verified premium shortlist available yet. Older or cash-only stocks are not substituted.")
            return
        if _verified_private_admin():
            st.caption(f"Shared F&O universe · technical data: {status['technical_covered']}/{len(DEFAULT_FNO_TICKERS)} · premium checked: {status['checked']}/{status['cash_candidates']} · unavailable: {status['unavailable']}")
            with st.expander("Screening diagnostics (admin only)"):
                st.json(status.get("cash_reasons",{})); from nfo_ws_candles import SHADOW; st.json({"NFO shadow validation (observed only)": SHADOW.status(pd.Timestamp.now(tz=IST).timestamp())})
        else:
            st.caption(f"Verified market coverage: {status['technical_covered']}/{len(DEFAULT_FNO_TICKERS)} stocks")
        if frame.empty:
            if status["anchor_missing"]:
                st.info("Previous-session close unavailable for some candidates; no unverified stock is ranked.")
            elif status["pending"]:
                st.info("Checking premium confirmations…")
            elif status["unavailable"]:
                st.info("Premium verification incomplete. No confirmed stock ranking is available yet.")
            elif status["technical_covered"]<len(DEFAULT_FNO_TICKERS):
                st.info("No qualifying stocks yet in verified data. Some securities have incomplete data.")
            else:
                st.info("No verified stock qualifies for this candle.")
            return
        # The only customer columns are rank and stock; directional color does
        # not expose strikes, scores, weights, features or model internals.
        if _verified_private_admin():
            st.dataframe(frame,hide_index=True,width="stretch")
        else:
            visible=frame.loc[:,["Rank","Stock"]].copy()
            markers=frame["Direction"].map({"LONG":"🟢 ","SHORT":"🔴 "}).fillna("")
            visible["Stock"]=markers+visible["Stock"].astype(str)
            st.dataframe(visible,hide_index=True,width="stretch")
            st.caption("Green: rising underlying candle · red: falling underlying candle.")
        if status["pending"]:
            st.caption("Partial premium coverage; additional verified contracts may change the ranks.")
        st.caption("Research observations, not guaranteed price movement or trading advice.")
    premium_rank()


def _private_render_paid_fno_and_index_tab() -> None:
    if not _verified_live_research("fno_index"):
        st.warning("Verified research access required.")
        return
    st.caption("Private administrator research workspace." if _verified_private_admin() else "Subscriber research workspace · Original IncredMT model outputs; market investments involve risk.")
    unlocked = _render_subscription_gate(
        module_key="fno_index", title="F&O & Index Analytics",
        subtitle="Original NSE-session-aligned pattern scanner and research rankings.",
        plans=[
            ("Option / F&O Monthly", "₹2,000 / month", "Billed monthly for F&O & Index setups"),
            ("Option / F&O 6 Months", "₹4,000 / 6 months", "Save ₹8,000 vs monthly billing"),
            ("Option / F&O Annual", "₹6,000 / year", "Best value annual F&O & Index access"),
        ],
    )
    if not unlocked:
        return
    _render_research_price_tools("fno", INDEX_TICKERS + DEFAULT_FNO_TICKERS, "fno_index")
    from market_data_service import get_service, fno_jobs
    service = get_service()
    refresh = st.button("Refresh available market data", key="refresh_market_fno_index") if service is None and os.environ.get("IMT_AUTOSCAN", "1") == "0" else False
    admin = _verified_private_admin()
    if admin:
        c1,c2,c3=st.columns([1.5,1.2,1.2])
        with c1:
            fno_count=st.slider("F&O stocks to include",10,len(DEFAULT_FNO_TICKERS),len(DEFAULT_FNO_TICKERS),10,key="paid_fno_count")
        with c2:
            tf_choice=st.selectbox("Scan timeframe",PAID_FNO_TIMEFRAMES,index=6,key="paid_fno_tf")
        with c3:
            lookback=st.selectbox("Momentum lookback (bars)",list(range(1,21)),index=9,key="paid_fno_lb")
        scan_mode=st.radio("F&O setup type",["Intraday","Positional"],horizontal=True,key="paid_fno_mode")
    else:
        scan_mode = st.radio("Market view", ["Intraday", "Positional"], horizontal=True, key="customer_fno_mode")
        timeframes = ["5m", "10m", "15m", "30m"] if scan_mode == "Intraday" else ["30m", "1h", "4h", "1d", "1w", "1mo"]
        tf_choice = st.selectbox("Timeframe", timeframes, index=0 if scan_mode == "Intraday" else 3, key=f"customer_fno_tf_{scan_mode}")
        fno_count = len(DEFAULT_FNO_TICKERS)
        lookback = 10
    _render_premium_reference_ranking(tuple(DEFAULT_FNO_TICKERS[:fno_count]), tf_choice)
    if admin and scan_mode == "Intraday" and tf_choice == "5m":
        with st.expander("Separate legacy first-candle research", expanded=False):
            _render_first_candle_momentum(tuple(DEFAULT_FNO_TICKERS[:fno_count]), module_key="fno_index")
    if scan_mode=="Intraday" and tf_choice not in {"5m","10m","15m","30m"}:
        st.info("Intraday mode is designed for 5m, 10m, 15m and 30m.")
    if scan_mode=="Positional" and tf_choice in {"5m","10m","15m"}:
        st.info("Positional mode is designed for 30m, 1h, 4h, daily, weekly and monthly.")
    clicked = st.button("Scan", type="primary", key="btn_paid_fno_scan", width="stretch")
    if service is not None:
        import sys
        jobs = fno_jobs(sys.modules[__name__], tf_choice, fno_count, lookback, scan_mode)
        selection = tuple(job.key for job in jobs)
        changed = st.session_state.get("imt_fno_auto_selection") != selection
        st.session_state["imt_fno_auto_selection"] = selection
        service.request(jobs, priority=bool(changed or clicked or refresh))
        views = [service.read(job) for job in jobs]
        keys = ("paid_fno_idx_df", "paid_fno_index_setups_df", "paid_fno_stocks_df")
        for key, view in zip(keys, views):
            # Always replace session result, including None, when selection changes.
            frame = view["frame"]
            st.session_state[key] = _refresh_result_status(frame) if frame is not None else None
        st.session_state["paid_fno_scan_tf"] = tf_choice
        st.session_state["paid_fno_scan_mode"] = scan_mode
        # Poll storage only. A new result triggers one normal rerun, not another scan.
        shown = tuple((v["boundary"], v["saved"], v["target"]) for v in views)
        @st.fragment(run_every=5.0)
        def scan_status():
            if not _verified_live_research("fno_index"):
                st.rerun()
            latest = [service.read(job) for job in jobs]
            # Group equal candle dates; identify stale or missing sections explicitly.
            groups = {}
            for label, current in zip(("Index snapshot", "Index setups", "F&O stocks"), latest):
                groups.setdefault(_prepared_scan_state(current), []).append(label)
            for message, labels in groups.items():
                st.caption(f"{', '.join(labels)} · {message}")
            if tuple((v["boundary"],v["saved"],v["target"]) for v in latest) != shown:
                st.rerun()
        scan_status()
    elif os.environ.get("IMT_AUTOSCAN", "1") == "0":
        # Explicit emergency compatibility mode only.
        if refresh:
            _clear_market_scan_caches()
        if clicked:
            try:
                with st.spinner("Scanning NSE indices and F&O stocks…"):
                    idx_snapshot=_scan_custom_universe(tuple(INDEX_TICKERS),interval="1d",period="1y",lookback_days=lookback,source_tag="paid_index_snapshot",legacy_snapshot=True)
                    idx_setups=_scan_custom_universe(tuple(INDEX_TICKERS),interval=tf_choice,period=PAID_FNO_PERIODS[tf_choice],lookback_days=lookback,source_tag="paid_index_setups",momentum_lookback_bars=lookback)
                    fno_df=_scan_custom_universe(tuple(DEFAULT_FNO_TICKERS[:fno_count]),interval=tf_choice,period=PAID_FNO_PERIODS[tf_choice],lookback_days=lookback,source_tag=f"paid_fno_{scan_mode.lower()}",momentum_lookback_bars=lookback)
                st.session_state.update(paid_fno_idx_df=idx_snapshot,paid_fno_index_setups_df=idx_setups,paid_fno_stocks_df=fno_df,paid_fno_scan_tf=tf_choice,paid_fno_scan_mode=scan_mode)
            except Exception as exc:
                st.error(f"F&O scanner could not complete: {exc}" if admin else "Could not refresh market data. Please try again shortly.")
    else:
        st.error("Automatic scanner is not running. Check Render startup logs (AUTO SCAN). No synchronous scan was started." if admin else "Market data is temporarily unavailable. Please check again shortly.")
        return
    idx_df=st.session_state.get("paid_fno_idx_df")
    idx_setups_df=st.session_state.get("paid_fno_index_setups_df")
    fno_df=st.session_state.get("paid_fno_stocks_df")
    active_tf=st.session_state.get("paid_fno_scan_tf",tf_choice)
    incomplete = []
    for label, scan in (("Index snapshot", idx_df), ("Index setups", idx_setups_df), ("F&O stocks", fno_df)):
        if scan is not None:
            notice = _coverage_notice(scan, label)
            if notice:
                incomplete.append(notice)
    if incomplete:
        st.caption("Partial data: " + " · ".join(incomplete))
    if idx_df is None and fno_df is None and idx_setups_df is None:
        if service is None:
            st.info("Choose a timeframe and run the F&O scan.")
        return
    # Keep the existing snapshot section separate and unchanged in purpose.
    st.markdown("#### NSE Index Snapshot")
    if idx_df is not None and not idx_df.empty:
        index_names = {
            "^NSEI": "NIFTY 50",
            "^NSEBANK": "NIFTY BANK",
            "^CNXIT": "NIFTY IT",
            "^CNXPHARMA": "NIFTY PHARMA",
            "^CNXFIN": "NIFTY FINANCIAL SERVICES",
            "^CNXFMCG": "NIFTY FMCG",
            "^CNXMIDCP": "NIFTY MIDCAP SELECT",
            "^CNXAUTO": "NIFTY AUTO",
            "^CNXMETAL": "NIFTY METAL",
        }
        st.caption(f"Daily indicators · Candle movement and times: {active_tf}" if admin else f"Daily close · Selected candle movement: {active_tf}")
        index_display = _index_snapshot_display(idx_df, idx_setups_df, active_tf)
        index_display["Ticker"] = index_display["Ticker"].replace(index_names)
        index_display = index_display.rename(columns={"Ticker": "Index Name"})
        if _verified_private_admin():
            st.dataframe(_direction_style(index_display, snapshot_movement=True), width="stretch", hide_index=True)
        elif _verified_live_research("fno_index"):
            _render_customer_cards(_subscriber_research_projection(index_display, snapshot=True), "index_snapshot", search=False)
    else:
        st.warning("No index snapshot data returned right now.")
    st.markdown(f"#### NSE Index Pattern Results · {active_tf}" if admin else f"#### Index Watchlist · {active_tf}")
    if idx_setups_df is not None and not idx_setups_df.empty:
        st.markdown(f"**All ranked index candidates ({len(idx_setups_df)})**" if admin else f"**{len(idx_setups_df)} indices**")
        _render_scan_table(idx_setups_df, "idx_setups", "fno_index")
    elif idx_setups_df is None:
        st.info("Index setups are being prepared.")
    else:
        st.info("No matching index patterns in the available results." if admin else "No matching indices in the available results.")
    mode_label=st.session_state.get('paid_fno_scan_mode',scan_mode)
    from premium_candle_rank import SUPPORTED as PREMIUM_TFS
    if not admin and active_tf in PREMIUM_TFS:
        return  # strict premium-confirmed stock list above is the only shortlist
    st.markdown(f"#### Separate underlying-only research · {active_tf}" if admin else f"#### Underlying-only research · {active_tf}")
    if admin:
        with st.expander("About precision ranking"):
            st.caption("Ranking uses technical, sector-relative, scanned-universe sector breadth, news and available option-chain evidence. Breadth covers the scanned universe only. Missing data is marked unavailable; the score is not a profit probability.")
    _render_institutional_shadow(fno_df)
    if fno_df is not None and not fno_df.empty:
        if admin:
            st.markdown(f"**All ranked F&O candidates ({len(fno_df)})**")
        _render_scan_table(fno_df, "fno_setups", "fno_index")
        if _verified_private_admin():
            live_feed.render_live_price_table(fno_df["Ticker"].tolist(), key="fno_live")
        pick=st.selectbox("Stock Chart Analysis (all ranked candidates)" if admin else "Choose stock to view chart",fno_df["Ticker"].tolist(),format_func=lambda x: str(x) if admin else str(x).removesuffix(".NS"),key="paid_fno_chart_pick")
        if _verified_private_admin() and st.button("Validate next-window follow-through (research only)",key="fno_forward_replay"):
            try:
                replay_cutoff=pd.Timestamp.now(tz=IST)
                frames=_fetch_paid_timeframe([str(pick)],active_tf,completed_as_of=replay_cutoff,recover_stale=False)
                summary,replayed=scanner_engine.backtest_forward_horizon(frames.get(str(pick)),active_tf,replay_cutoff)
                st.json(summary)
                if not replayed.empty:
                    st.dataframe(replayed,width="stretch",hide_index=True)
            except Exception as exc:
                st.warning(f"Forward research replay unavailable: {type(exc).__name__}")
        row=fno_df[fno_df["Ticker"]==pick].iloc[0]
        chart_tf = active_tf if active_tf in PAID_FNO_TIMEFRAMES else "1d"
        chart_period = PAID_FNO_PERIODS.get(chart_tf, "1y")
        if st.toggle("Show stock chart", value=False, key="imt_fno_show_chart"):
            render_realtime_stock_chart(key_prefix="fno", ticker=str(pick), interval=chart_tf, period=chart_period, module_key="fno_index")
        if _verified_private_admin() and st.button("Run chronological holdout validation (research only)", key="fno_holdout_btn"):
            try:
                hist = yf.Ticker(str(pick)).history(period="5y", interval="1d", auto_adjust=True)
                bt = walk_forward_holdout(hist, horizon=max(1, int(lookback)))
                st.json(bt)
            except Exception as exc:
                st.warning(f"Historical check unavailable: {exc}")
    elif fno_df is None:
        st.info("Preparing F&O results automatically. Verified data will appear here when available.")
    else:
        st.info("No matching F&O patterns in the available results." if admin else "No matching stocks in the available results.")


def _private_render_paid_swing_trading_tab() -> None:
    if not _verified_live_research("swing"):
        st.warning("Verified research access required.")
        return
    st.caption("Private administrator research workspace." if _verified_private_admin() else "Subscriber research workspace · Original IncredMT model outputs; market investments involve risk.")
    unlocked = _render_subscription_gate(
        module_key="swing",
        title="Price Trend Analytics",
        subtitle="Original multi-day momentum and trend-pattern research.",
        plans=[
            ("Swing Monthly", "₹1,000 / month", "Billed monthly for swing trading setups"),
            ("Swing 6 Months", "₹3,000 / 6 months", "Save ₹3,000 vs monthly billing"),
            ("Swing Annual", "₹5,000 / year", "Full-year swing trading scanner access"),
        ],
    )
    if not unlocked:
        return
    _render_premium_reference_ranking(tuple(SWING_CANDIDATE_TICKERS), "1d", module_key="swing")
    st.caption("Listed F&O stocks only in the premium shortlist above. Underlying-only swing research is separate; non-F&O stocks have no option reference.")
    _render_research_price_tools("swing", SWING_CANDIDATE_TICKERS, "swing")
    import sys
    from market_data_service import get_service, swing_job
    service = get_service()

    admin = _verified_private_admin()
    if admin:
        c1, c2, c3 = st.columns([1.5, 1.5, 1.5])
        with c1:
            swing_lb = st.selectbox("Swing window (days)", list(range(1, 21)), index=19, key="swing_lb_days")
        with c2:
            min_ret = st.number_input("Min window return (%)", min_value=-20.0, max_value=50.0, value=2.0, step=1.0, key="swing_min_ret")
        with c3:
            require_50dma = st.checkbox("Require price above 50-DMA", value=True, key="swing_req_50dma")
    else:
        swing_lb, min_ret, require_50dma = 20, 2.0, True

    if service is None:
        st.session_state["paid_swing_df"] = None
        st.error("Automatic scanner is not running. Check Render startup logs." if admin else "Market data is temporarily unavailable. Please check again shortly.")
        return
    job = swing_job(sys.modules[__name__], swing_lb, min_ret, require_50dma)
    changed = st.session_state.get("imt_swing_auto_selection") != job.key
    st.session_state["imt_swing_auto_selection"] = job.key
    clicked = st.button("Scan", type="primary", key="btn_paid_swing_scan", width="stretch")
    df = _read_paid_daily_prepared(service, job, "paid_swing_df", module_key="swing", priority=bool(changed or clicked))
    if df is None:
        return
    _render_institutional_shadow(df)
    if df.empty:
        st.warning("No matching swing setups. Adjust the filters to explore more stocks." if admin else "No matching stocks in the latest available results.")
        return

    st.markdown(f"#### Separate underlying-only Swing research ({len(df)})")
    _render_scan_table(df, "swing_setups", "swing")
    pick = st.selectbox("Stock Chart Analysis (swing stocks)" if admin else "Choose stock to view chart", df["Ticker"].tolist(), format_func=lambda x: str(x) if admin else str(x).removesuffix(".NS"), key="swing_chart_pick")
    if _verified_private_admin() and st.button("Run chronological holdout validation (research only)", key="swing_backtest_btn"):
        try:
            hist = yf.Ticker(str(pick)).history(period="5y", interval="1d", auto_adjust=True)
            bt = walk_forward_holdout(hist, horizon=max(1, int(swing_lb)))
            st.json(bt)
        except Exception as exc:
            st.warning(f"Historical check unavailable: {exc}")
    row = df[df["Ticker"] == pick].iloc[0]
    if st.toggle("Show stock chart", value=False, key="imt_swing_show_chart"):
        render_realtime_stock_chart(key_prefix="swing",
            module_key="swing",
            ticker=str(pick),
            interval="1d",
            period="6mo",
            stop_loss=row.get("StopLoss"),
            target_1r=row.get("Target1R"),
            target_2r=row.get("Target2R"),
        )


def _private_render_paid_investment_tab() -> None:
    if not _verified_live_research("investment"):
        st.warning("Verified research access required.")
        return
    st.caption("Private administrator research workspace." if _verified_private_admin() else "Subscriber research workspace · Original IncredMT model outputs; market investments involve risk.")
    unlocked = _render_subscription_gate(
        module_key="investment",
        title="Long-Term Market Analytics",
        subtitle="Original long-horizon trend and precision research.",
        plans=[
            ("Investment Annual", "₹5,000 / year", "Full-year long-term investment scanner access"),
        ],
    )
    if not unlocked:
        return
    _render_research_price_tools("investment", INVESTMENT_CANDIDATE_TICKERS, "investment")
    import sys
    from market_data_service import get_service, investment_job
    service = get_service()

    admin = _verified_private_admin()
    if admin:
        c1, c2 = st.columns([1.5, 1.5])
        with c1:
            inv_lb = st.selectbox("Medium/long lookback (selected timeframe bars)", list(range(1, 31)), index=29, key="inv_lb_days")
        with c2:
            require_200dma = st.checkbox("Require price above 200-DMA", value=True, key="inv_req_200dma")
    else:
        inv_lb, require_200dma = 30, True

    if service is None:
        st.session_state["paid_inv_df"] = None
        st.error("Automatic scanner is not running. Check Render startup logs." if admin else "Market data is temporarily unavailable. Please check again shortly.")
        return
    inv_tf = st.selectbox("Timeframe", ["1d","1w","1mo"], index=0, key="inv_research_tf")
    if inv_tf == "1d":
        _render_premium_reference_ranking(tuple(INVESTMENT_CANDIDATE_TICKERS), inv_tf, module_key="investment")
        st.caption("Listed F&O stocks only in the premium shortlist above. Underlying-only investment research is separate.")
    else:
        st.caption("Weekly/monthly cash research is not premium-confirmed. A rolling series across option expiries is not a single verified premium candle.")
        with st.expander("Separate daily premium confirmation (F&O only)", expanded=False):
            _render_premium_reference_ranking(tuple(INVESTMENT_CANDIDATE_TICKERS), "1d", module_key="investment")
    job = investment_job(sys.modules[__name__], inv_lb, require_200dma, timeframe=inv_tf)
    changed = st.session_state.get("imt_investment_auto_selection") != job.key
    st.session_state["imt_investment_auto_selection"] = job.key
    clicked = st.button("Scan", type="primary", key="btn_paid_inv_scan", width="stretch")
    df = _read_paid_daily_prepared(service, job, "paid_inv_df", module_key="investment", priority=bool(changed or clicked))
    if df is None:
        return
    _render_institutional_shadow(df)
    if df.empty:
        st.warning("No investment stocks matched the 200-DMA filter right now." if admin else "No matching stocks in the latest available results.")
        return

    st.markdown(f"#### Separate underlying-only Investment research · {inv_tf}")
    _render_scan_table(df, "invest_setups", "investment")
    pick = st.selectbox("Stock Chart Analysis (investment stocks)" if admin else "Choose stock to view chart", df["Ticker"].tolist(), format_func=lambda x: str(x) if admin else str(x).removesuffix(".NS"), key="inv_chart_pick")
    if _verified_private_admin() and st.button("Run chronological holdout validation (research only)", key="investment_backtest_btn"):
        try:
            hist = yf.Ticker(str(pick)).history(period="5y", interval="1d", auto_adjust=True)
            bt = walk_forward_holdout(hist, horizon=max(1, int(inv_lb)))
            st.json(bt)
        except Exception as exc:
            st.warning(f"Historical check unavailable: {exc}")
    row = df[df["Ticker"] == pick].iloc[0]
    if st.toggle("Show stock chart", value=False, key="imt_investment_show_chart"):
        render_realtime_stock_chart(key_prefix="investment",
            module_key="investment",
            ticker=str(pick),
            interval=inv_tf,
            period=PAID_FNO_PERIODS[inv_tf],
            stop_loss=row.get("StopLoss"),
            target_1r=row.get("Target1R"),
            target_2r=row.get("Target2R"),
        )

