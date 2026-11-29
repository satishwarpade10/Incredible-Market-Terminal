import contextlib
import io
import logging
from dataclasses import dataclass, field
from datetime import datetime, time
from typing import Callable, Dict, Iterable, List, Optional
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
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


@st.cache_data(ttl=900, show_spinner=False)
def _cached_fin1_scan(
    tickers_tuple: tuple,
    latest_only: bool,
    include_intraday_fallback: bool,
) -> Dict[str, pd.DataFrame]:
    cfg = ScannerConfig(
        tickers=list(tickers_tuple),
        latest_only=latest_only,
        include_intraday_fallback=include_intraday_fallback,
    )
    return run_scanner(config=cfg)


def render_fin1_scanner_tab() -> None:
    now_ist = datetime.now(IST)
    st.subheader("Fin1 Multi-Timeframe Scanner")
    st.caption(f"IST Clock: {now_ist.strftime('%Y-%m-%d %H:%M:%S %Z')}")

    max_tickers = st.slider(
        "Tickers to scan (lower = faster)",
        min_value=10,
        max_value=len(DEFAULT_FNO_TICKERS),
        value=min(50, len(DEFAULT_FNO_TICKERS)),
        step=10,
        key="fin1_max_tickers",
    )
    latest_only = st.checkbox("Latest bar / live intraday only", value=True, key="fin1_latest_only")
    include_fallback = st.checkbox("Fallback to latest market session when closed", value=True, key="fin1_fallback")

    if st.button("Run Fin1 Scanner", type="primary", key="fin1_run_btn"):
        selected = tuple(DEFAULT_FNO_TICKERS[:max_tickers])
        with st.spinner("Scanning multi-timeframe F&O signals..."):
            tabs = _cached_fin1_scan(selected, latest_only, include_fallback)

        st.write(
            "Signal counts:",
            {k: len(v) for k, v in tabs.items() if k in {"5m", "30m", "1d", "1w", "1mo", "all"}},
        )
        all_df = tabs.get("all", pd.DataFrame(columns=SIGNAL_COLUMNS))
        st.dataframe(all_df, use_container_width=True, hide_index=True)

        if not all_df.empty:
            st.download_button(
                "Download Fin1 Signals CSV",
                all_df.to_csv(index=False).encode("utf-8"),
                file_name="fin1_scanner_signals.csv",
                mime="text/csv",
                key="fin1_download_csv",
            )