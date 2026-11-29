import contextlib
import io
import logging
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import datetime, time
from email.utils import parsedate_to_datetime
from typing import Callable, Dict, Iterable, List, Optional, Tuple
from urllib.parse import quote_plus
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import requests
import streamlit as st
import yfinance as yf

IST = ZoneInfo("Asia/Kolkata")
MARKET_OPEN = time(9, 15)
MARKET_CLOSE = time(15, 30)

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
    "ICICIPRULI.NS", "TRENT.NS", "BEL.NS", "HAL.NS", "IOC.NS",
    "GAIL.NS", "BANKBARODA.NS", "PNB.NS", "CANBK.NS", "FEDERALBNK.NS",
    "IDFCFIRSTB.NS", "AUBANK.NS", "CHOLAFIN.NS", "SHRIRAMFIN.NS", "MUTHOOTFIN.NS",
    "RECLTD.NS", "PFC.NS", "IRCTC.NS", "TVSMOTOR.NS", "ASHOKLEY.NS",
    "BOSCHLTD.NS", "MOTHERSON.NS", "BHARATFORG.NS", "BALKRISIND.NS", "MRF.NS",
    "ZOMATO.NS", "JIOFIN.NS", "DLF.NS", "GODREJPROP.NS", "OBEROIRLTY.NS",
    "PRESTIGE.NS", "PHNX.NS", "HAVELLS.NS", "VOLTAS.NS", "CROMPTON.NS",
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

TIMEFRAME_SPECS: List[Tuple[str, str, str]] = [
    ("1mo", "5y", "Run Monthly Scanner"),
    ("1w", "3y", "Run Weekly Scanner"),
    ("1d", "1y", "Run Day Scanner"),
    ("30m", "30d", "Run 30min Scanner"),
    ("5m", "5d", "Run 5min Scanner"),
]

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
        if total_tickers == 1:
            return raw
        return pd.DataFrame()

    if total_tickers == 1:
        return raw
    return pd.DataFrame()


def fetch_batch_ohlcv(
    tickers: List[str],
    interval: str,
    period: str,
    batch_size: int = 40,
) -> Dict[str, pd.DataFrame]:
    results: Dict[str, pd.DataFrame] = {}
    yf_logger = logging.getLogger("yfinance")
    prev_level = yf_logger.level
    yf_logger.setLevel(logging.CRITICAL)

    try:
        for i in range(0, len(tickers), batch_size):
            batch = tickers[i : i + batch_size]
            if not batch:
                continue

            buf_out, buf_err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(buf_out), contextlib.redirect_stderr(buf_err):
                raw = yf.download(
                    tickers=" ".join(batch),
                    period=period,
                    interval=interval,
                    group_by="ticker",
                    threads=True,
                    auto_adjust=False,
                    progress=False,
                )

            for tkr in batch:
                sliced = _extract_ticker_slice(raw, tkr, total_tickers=len(batch))
                norm = _normalize_single_ohlcv(sliced)
                if not norm.empty:
                    results[tkr] = norm
    finally:
        yf_logger.setLevel(prev_level)

    return results


def _prepare_live_intraday_bars(
    df: pd.DataFrame,
    now_ist: Optional[datetime] = None,
    include_fallback: bool = True,
) -> pd.DataFrame:
    if df is None or df.empty:
        return pd.DataFrame()

    now_ist = now_ist or datetime.now(IST)
    session_df = df.between_time(MARKET_OPEN, MARKET_CLOSE, inclusive="both")
    if session_df.empty:
        session_df = df.copy()

    today_str = now_ist.strftime("%Y-%m-%d")
    today_bars = session_df[session_df.index.strftime("%Y-%m-%d") == today_str]

    if not today_bars.empty and now_ist.weekday() < 5:
        if now_ist.time() < MARKET_CLOSE:
            eligible = today_bars[today_bars.index.time <= now_ist.time()]
            if not eligible.empty:
                return eligible.tail(1)
        return today_bars.tail(1)

    if not include_fallback:
        return pd.DataFrame()

    latest_date = session_df.index[-1].strftime("%Y-%m-%d")
    latest_session_bars = session_df[session_df.index.strftime("%Y-%m-%d") == latest_date]
    if latest_session_bars.empty:
        return session_df.tail(1)
    return latest_session_bars.tail(1)


def _compute_pattern_signals(
    ticker: str,
    timeframe: str,
    df: pd.DataFrame,
    config: ScannerConfig,
    candidate_indices: Optional[pd.DatetimeIndex] = None,
    source_label: str = "live_scanner",
) -> pd.DataFrame:
    min_bars = max(config.consol_lookback, config.bottom_lookback) + 2
    if df is None or len(df) < min_bars:
        return pd.DataFrame(columns=SIGNAL_COLUMNS)

    work = df.copy()
    high = work["High"]
    low = work["Low"]
    close = work["Close"]

    consol_high = high.shift(1).rolling(config.consol_lookback, min_periods=config.consol_lookback).max()
    consol_low = low.shift(1).rolling(config.consol_lookback, min_periods=config.consol_lookback).min()
    bottom_low = low.shift(1).rolling(config.bottom_lookback, min_periods=config.bottom_lookback).min()

    consol_range_pct = np.where(
        consol_low > 0,
        ((consol_high - consol_low) / consol_low) * 100.0,
        np.nan,
    )

    is_bottom_zone = low <= (bottom_low * 1.015)
    is_tight_consol = pd.Series(consol_range_pct, index=work.index) <= config.max_consolidation_range_pct
    is_higher_high = high > consol_high
    is_bull_close = close > work["Open"]

    cond_consol = is_bottom_zone & is_tight_consol & is_bull_close
    cond_hh = is_bottom_zone & is_higher_high & is_bull_close
    any_signal = cond_consol | cond_hh

    target_idx = work.index if candidate_indices is None else work.index.intersection(candidate_indices)
    if len(target_idx) == 0:
        return pd.DataFrame(columns=SIGNAL_COLUMNS)

    rows: List[dict] = []
    for dt in target_idx:
        if not bool(any_signal.loc[dt]):
            continue

        c_val = float(close.loc[dt])
        c_high = float(consol_high.loc[dt]) if pd.notna(consol_high.loc[dt]) else np.nan
        c_low = float(consol_low.loc[dt]) if pd.notna(consol_low.loc[dt]) else np.nan
        rng_pct = float(pd.Series(consol_range_pct, index=work.index).loc[dt])

        sl_candidates = [v for v in [float(low.loc[dt]), c_low] if np.isfinite(v) and v > 0]
        if not sl_candidates or c_val <= 0:
            continue
        stop_loss = min(sl_candidates)
        if stop_loss >= c_val:
            stop_loss = round(c_val * 0.985, 2)

        risk_per_share = c_val - stop_loss
        if risk_per_share <= 0:
            continue

        risk_pct = (risk_per_share / c_val) * 100.0
        target_1r = c_val + (1.0 * risk_per_share)
        target_2r = c_val + (2.0 * risk_per_share)

        if bool(cond_consol.loc[dt]) and bool(cond_hh.loc[dt]):
            pattern = "Bottom+Consol+HigherHigh"
        elif bool(cond_hh.loc[dt]):
            pattern = "Bottom+HigherHigh"
        else:
            pattern = "Bottom+Consol"

        struct_pos = "BreakoutAboveConsol" if (np.isfinite(c_high) and c_val > c_high) else "InsideOrBase"

        rows.append(
            {
                "Ticker": ticker,
                "Timeframe": timeframe,
                "Timestamp": dt.strftime("%Y-%m-%d %H:%M:%S %Z"),
                "Pattern": pattern,
                "Close": round(c_val, 2),
                "ConsolidationHigh": round(c_high, 2) if np.isfinite(c_high) else np.nan,
                "ConsolidationLow": round(c_low, 2) if np.isfinite(c_low) else np.nan,
                "ConsolRangePct": round(rng_pct, 2) if np.isfinite(rng_pct) else np.nan,
                "StopLoss": round(stop_loss, 2),
                "Target1R": round(target_1r, 2),
                "Target2R": round(target_2r, 2),
                "RiskPct": round(risk_pct, 2),
                "StructPos": struct_pos,
                "Source": source_label,
            }
        )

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

    return _safe_concat(frames, SIGNAL_COLUMNS)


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
    ohlcv_map = fetch_batch_ohlcv(
        tickers=cfg.tickers,
        interval=timeframe,
        period=period,
        batch_size=cfg.batch_size,
    )
    return scan_timeframe_candles(
        ohlcv_by_ticker=ohlcv_map,
        timeframe=timeframe,
        config=cfg,
        latest_only=cfg.latest_only,
        now_ist=datetime.now(IST),
    )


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
        ohlcv_map = fetch_batch_ohlcv(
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


@st.cache_data(ttl=600, show_spinner=False)
def _cached_single_tf_scan(
    timeframe: str,
    tickers_tuple: tuple,
    latest_only: bool,
    include_fallback: bool,
) -> pd.DataFrame:
    return run_single_timeframe_scan(
        timeframe=timeframe,
        tickers=list(tickers_tuple),
        latest_only=latest_only,
        include_intraday_fallback=include_fallback,
    )


@st.cache_data(ttl=120, show_spinner=False)
def fetch_realtime_stock_chart_data(ticker: str, interval: str = "5m", period: str = "5d") -> pd.DataFrame:
    yf_logger = logging.getLogger("yfinance")
    prev = yf_logger.level
    yf_logger.setLevel(logging.CRITICAL)
    try:
        buf_out, buf_err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(buf_out), contextlib.redirect_stderr(buf_err):
            raw = yf.download(
                tickers=ticker,
                period=period,
                interval=interval,
                auto_adjust=False,
                progress=False,
                threads=False,
            )
        return _normalize_single_ohlcv(raw)
    finally:
        yf_logger.setLevel(prev)


def render_realtime_stock_chart(
    ticker: str,
    interval: str = "5m",
    period: str = "5d",
    stop_loss: Optional[float] = None,
    target_1r: Optional[float] = None,
    target_2r: Optional[float] = None,
) -> None:
    df = fetch_realtime_stock_chart_data(ticker=ticker, interval=interval, period=period)
    if df.empty:
        st.warning(f"No real-time OHLC bars returned for {ticker} ({interval}).")
        return

    latest_close = float(df["Close"].iloc[-1])
    prev_close = float(df["Close"].iloc[-2]) if len(df) > 1 else latest_close
    pct_change = ((latest_close - prev_close) / prev_close * 100.0) if prev_close else 0.0
    last_bar_time = df.index[-1].strftime("%Y-%m-%d %H:%M %Z")

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Stock", ticker)
    m2.metric("Last Traded / Bar Close", f"₹{latest_close:,.2f}", f"{pct_change:+.2f}%")
    m3.metric("Interval / Window", f"{interval} ({period})")
    m4.metric("Latest Bar (IST)", last_bar_time)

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
        title=f"Real-Time Chart — {ticker} ({interval})",
        height=500,
        xaxis_rangeslider_visible=False,
        template="plotly_white",
        hovermode="x unified",
        margin=dict(l=12, r=12, t=50, b=12),
    )
    fig.update_yaxes(title_text="Price (₹)", row=1, col=1)
    fig.update_yaxes(title_text="Volume", row=2, col=1)

    st.plotly_chart(fig, use_container_width=True)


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


@st.cache_data(ttl=300, show_spinner=False)
def fetch_open_financial_news(watchlist_tickers: Tuple[str, ...] = ()) -> pd.DataFrame:
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        "Accept": "application/rss+xml, application/xml, text/xml, */*",
    }
    rows: List[dict] = []

    for src_name, feed_url in OPEN_RSS_FEEDS:
        try:
            resp = requests.get(feed_url, headers=headers, timeout=8)
            if resp.ok and resp.text:
                rows.extend(_parse_rss_items(resp.text, src_name, limit=18))
        except Exception:
            continue

    gnews_queries = [
        ("Market News (Open)", "Indian stock market NSE Nifty Sensex"),
        ("Business & Economy", "RBI SEBI corporate earnings India"),
    ]
    for src_label, q in gnews_queries:
        g_url = f"https://news.google.com/rss/search?q={quote_plus(q)}&hl=en-IN&gl=IN&ceid=IN:en"
        try:
            resp = requests.get(g_url, headers=headers, timeout=8)
            if resp.ok and resp.text:
                rows.extend(_parse_rss_items(resp.text, src_label, limit=15))
        except Exception:
            continue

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


def render_latest_financial_news_tab(watchlist_tickers: Optional[List[str]] = None) -> None:
    st.markdown("### Latest Financial News")
    st.caption(
        "Automatically fetched from open public feeds: **Moneycontrol**, **Business Standard**, **Mint**, and **Yahoo Finance**."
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

    with c_src:
        sources = ["All Sources"] + sorted(news_df["Source"].unique().tolist())
        selected_source = st.selectbox("Source", sources, key="news_source_filter")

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

    for _, item in filtered.head(45).iterrows():
        src_badge = f"`{item['Source']}`"
        pub_txt = f" • *{item['Published']}*" if item.get("Published") else ""
        if item.get("Link"):
            st.markdown(f"{src_badge}{pub_txt}<br>[**{item['Headline']}**]({item['Link']})", unsafe_allow_html=True)
        else:
            st.markdown(f"{src_badge}{pub_txt}<br>**{item['Headline']}**", unsafe_allow_html=True)
        st.markdown("<hr style='margin:0.45rem 0;border:none;border-top:1px solid #e2e8f0;'>", unsafe_allow_html=True)


def render_daily_scanner_tab() -> None:
    now_ist = datetime.now(IST)

    if "daily_scan_results" not in st.session_state:
        st.session_state["daily_scan_results"] = {}
    if "daily_active_tf" not in st.session_state:
        st.session_state["daily_active_tf"] = "1d"

    st.markdown("### Daily Multi-Timeframe Scanner")
    st.caption(f"IST Clock: {now_ist.strftime('%Y-%m-%d %H:%M:%S %Z')} • Run any timeframe independently below")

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
        latest_only = st.checkbox("Latest bar / live intraday only", value=True, key="daily_latest_only")
    with c3:
        include_fallback = st.checkbox("Fallback when market closed", value=True, key="daily_fallback")

    selected_tickers = tuple(DEFAULT_FNO_TICKERS[:max_tickers])

    st.markdown("**Select a Scanner Timeframe to Run:**")
    btn_cols = st.columns(5)
    for idx, (tf_code, _, btn_label) in enumerate(TIMEFRAME_SPECS):
        with btn_cols[idx]:
            if st.button(btn_label, key=f"btn_scan_{tf_code}", type=("primary" if tf_code == "1d" else "secondary")):
                with st.spinner(f"Running {tf_code} scanner across {len(selected_tickers)} F&O stocks..."):
                    tf_df = _cached_single_tf_scan(tf_code, selected_tickers, latest_only, include_fallback)
                st.session_state["daily_scan_results"][tf_code] = tf_df
                st.session_state["daily_active_tf"] = tf_code

    results_map: Dict[str, pd.DataFrame] = st.session_state["daily_scan_results"]
    available_tfs = [tf for tf, _, _ in TIMEFRAME_SPECS if tf in results_map]

    if not available_tfs:
        st.info("Click **Run Monthly Scanner**, **Run Weekly Scanner**, **Run Day Scanner**, **Run 30min Scanner**, or **Run 5min Scanner** above to generate signals.")
        return

    default_tf = st.session_state["daily_active_tf"] if st.session_state["daily_active_tf"] in available_tfs else available_tfs[-1]
    view_tf = st.selectbox(
        "View scanned timeframe results",
        options=available_tfs,
        index=available_tfs.index(default_tf),
        key="daily_view_tf_select",
    )
    st.session_state["daily_active_tf"] = view_tf

    df_view = results_map[view_tf]

    total_sigs = len(df_view)
    breakout_cnt = int((df_view["StructPos"] == "BreakoutAboveConsol").sum()) if total_sigs else 0
    avg_risk = float(df_view["RiskPct"].mean()) if total_sigs else 0.0
    unique_stocks = int(df_view["Ticker"].nunique()) if total_sigs else 0

    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Shortlisted Signals", f"{total_sigs}")
    k2.metric("Unique Stocks", f"{unique_stocks}")
    k3.metric("Breakout Above Consol", f"{breakout_cnt}")
    k4.metric("Avg Risk %", f"{avg_risk:.2f}%")

    if df_view.empty:
        st.warning(f"No matching signals found on the **{view_tf}** timeframe for the selected tickers.")
        return

    st.dataframe(df_view, use_container_width=True, hide_index=True)

    st.download_button(
        f"Download {view_tf} Daily Signals CSV",
        df_view.to_csv(index=False).encode("utf-8"),
        file_name=f"daily_scanner_{view_tf}_signals.csv",
        mime="text/csv",
        key=f"daily_download_{view_tf}",
    )

    st.markdown("---")
    st.markdown("#### Real-Time Shortlisted Stock Chart")
    shortlisted_options = [
        f"{r['Ticker']} — {r['Pattern']} (Close ₹{r['Close']})"
        for _, r in df_view.iterrows()
    ]
    picked_idx = st.selectbox(
        "Click / select a shortlisted screener stock to view its real-time chart",
        options=list(range(len(shortlisted_options))),
        format_func=lambda i: shortlisted_options[i],
        key=f"rt_chart_pick_{view_tf}",
    )
    picked_row = df_view.iloc[picked_idx]

    rt_interval_default = "5m" if view_tf in {"5m", "30m"} else "15m"
    rt_period_default = "5d" if view_tf in {"5m", "30m"} else "1mo"

    c_int, c_per = st.columns(2)
    with c_int:
        rt_interval = st.selectbox(
            "Real-time chart interval",
            options=["1m", "5m", "15m", "30m", "1h", "1d"],
            index=["1m", "5m", "15m", "30m", "1h", "1d"].index(rt_interval_default),
            key=f"rt_interval_{view_tf}",
        )
    with c_per:
        rt_period = st.selectbox(
            "Real-time lookback window",
            options=["1d", "5d", "1mo", "3mo", "6mo", "1y"],
            index=["1d", "5d", "1mo", "3mo", "6mo", "1y"].index(rt_period_default),
            key=f"rt_period_{view_tf}",
        )

    render_realtime_stock_chart(
        ticker=str(picked_row["Ticker"]),
        interval=rt_interval,
        period=rt_period,
        stop_loss=picked_row.get("StopLoss"),
        target_1r=picked_row.get("Target1R"),
        target_2r=picked_row.get("Target2R"),
    )
