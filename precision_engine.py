"""Incredible Market Terminal — multi-factor precision research engine.
Market prices: Angel One only. Shared public RSS headlines are optional.
Fundamental and option-chain evidence is unavailable until verified endpoints
are integrated. Missing evidence contributes zero; scoring weights and research
rules are preserved. TechnicalScore is evidence, not a win probability.
"""
from __future__ import annotations

import math
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, Dict, Optional

import numpy as np
import pandas as pd
import angel_data
import scanner_engine

MAX_WORKERS = 2
CACHE_TTL = {"ret": 900, "market": 600}

# ---------------------------------------------------------------- tiny TTL cache
_cache: Dict[Any, tuple] = {}
_cache_lock = threading.Lock()


def _cached(kind: str, key: str, fn: Callable[[], Any]) -> Any:
    k, now = (kind, key), time.monotonic()
    with _cache_lock:
        hit = _cache.get(k)
        if hit and now - hit[0] < CACHE_TTL[kind]:
            return hit[1]
    val = fn()
    with _cache_lock:
        if len(_cache) >= 512:  # bound small scalar summaries
            _cache.clear()
        _cache[k] = (now, val)
    return val


# ----------------------------------------------------------------- sector maps
# Existing index proxies; market proxies, not official NSE sector breadth feeds.
SECTOR_PROXY = {
    "Information Technology": "^CNXIT", "Banking": "^NSEBANK", "Financial Services": "^CNXFIN",
    "Automobile": "^CNXAUTO", "Pharmaceuticals": "^CNXPHARMA", "FMCG": "^CNXFMCG",
    "Metals": "^CNXMETAL", "Energy": "^CNXENERGY", "Realty": "^CNXREALTY",
    "Healthcare": "^CNXPHARMA", "Capital Goods": "^CNXINFRA", "Telecom": "^CNXINFRA",
    "Diversified": "^NSEI",
}
SECTOR_BY_SYMBOL: Dict[str, str] = {}


def _map_sector(names: str, sector: str) -> None:
    for n in names.split():
        SECTOR_BY_SYMBOL[n + ".NS"] = sector


_map_sector("TCS INFY WIPRO HCLTECH TECHM LTM PERSISTENT COFORGE MPHASIS KPITTECH TATAELXSI OFSS", "Information Technology")
_map_sector("HDFCBANK ICICIBANK KOTAKBANK SBIN AXISBANK INDUSINDBK BANKBARODA PNB CANBK FEDERALBNK IDFCFIRSTB AUBANK", "Banking")
_map_sector("BAJFINANCE BAJAJFINSV CHOLAFIN SHRIRAMFIN MUTHOOTFIN RECLTD PFC JIOFIN ABCAPITAL MANAPPURAM LTF", "Financial Services")
_map_sector("MARUTI M&M EICHERMOT TVSMOTOR HEROMOTOCO ASHOKLEY BOSCHLTD MOTHERSON BHARATFORG BALKRISIND", "Automobile")
_map_sector("SUNPHARMA CIPLA DRREDDY DIVISLAB LUPIN AUROPHARMA BIOCON TORNTPHARM ALKEM MAXHEALTH APOLLOHOSP", "Pharmaceuticals")
_map_sector("HINDUNILVR ITC BRITANNIA DABUR MARICO GODREJCP COLPAL TATACONSUM VBL UBL", "FMCG")
_map_sector("JSWSTEEL TATASTEEL HINDALCO VEDL NMDC NATIONALUM SAIL JINDALSTEL COALINDIA", "Metals")
_map_sector("RELIANCE ONGC BPCL IOC GAIL NTPC POWERGRID PETRONET HINDPETRO", "Energy")
_map_sector("DLF GODREJPROP OBEROIRLTY PRESTIGE PHNX", "Realty")
_map_sector("LT SIEMENS ABB CGPOWER BHEL CUMMINSIND BEL HAL", "Capital Goods")
_map_sector("BHARTIARTL IDEA INDUSTOWER TATACOMM", "Telecom")
_map_sector("ASIANPAINT TITAN TRENT PIDILITIND HAVELLS VOLTAS POLYCAB DIXON DMART", "Diversified")


def _safe_float(x) -> float:
    try:
        x = float(x)
        return x if math.isfinite(x) else np.nan
    except Exception:
        return np.nan


def _pct(x) -> float:
    v = _safe_float(x)
    return v * 100 if np.isfinite(v) else np.nan


# --------------------------------------------------------------- data fetchers
def _daily_history(symbol: str) -> pd.DataFrame:
    """Reuse the same 1y disk-cache key as the main scanner; no secondary provider.
    Ignore stale historical snapshots in precision factors rather than scoring them.
    """
    try:
        now = pd.Timestamp.now(tz=scanner_engine.IST)
        h = angel_data.fetch_ohlcv(symbol, "1d", "1y")
        if h is None or h.empty:
            return pd.DataFrame()
        h = scanner_engine.completed_bars(h.sort_index(), "1d", now)
        expected = scanner_engine.expected_completed_end("1d", now)
        if h.empty or expected is None or scanner_engine.candle_end_times(h.index[-1:], "1d")[0] < expected:
            return pd.DataFrame()
        return h
    except Exception:
        return pd.DataFrame()


def _daily_key() -> str:
    return str(scanner_engine.expected_completed_end("1d"))


def _period_return(symbol: str, period: str = "3mo") -> float:
    def go():
        try:
            h = _daily_history(symbol)
            if h.empty:
                return np.nan
            months = int(period[:-2]) if period.endswith("mo") else 3
            idx = pd.DatetimeIndex(h.index)
            idx = idx.tz_localize(scanner_engine.IST) if idx.tz is None else idx.tz_convert(scanner_engine.IST)
            cutoff = pd.Timestamp.now(tz=scanner_engine.IST).normalize() - pd.DateOffset(months=months)
            c = pd.to_numeric(h.loc[idx >= cutoff, "Close"], errors="coerce").dropna()
            return float((c.iloc[-1] / c.iloc[0] - 1) * 100) if len(c) >= 10 and c.iloc[0] > 0 else np.nan
        except Exception:
            return np.nan
    return _cached("ret", f"{symbol}|{period}|{_daily_key()}", go)


_FUND_COLS = ("RevenueGrowthPct", "EarningsGrowthPct", "ProfitMarginPct", "ROEPct",
              "DebtToEquity", "PE", "ForwardPE", "PriceToBook")
_OPTION_COLS = ("CallOpenInterest", "PutOpenInterest", "PutCallOIRatio")


def _fundamental_snapshot(symbol: str) -> dict:
    return {**{k: np.nan for k in _FUND_COLS},
            "FundamentalDataStatus": "Unavailable — no verified fundamentals feed"}


_POS = ("order win", "contract win", "wins contract", "profit rises", "profit jumps", "record revenue",
        "upgrade", "approval", "capacity expansion", "buyback", "dividend")
_NEG = ("fraud", "default", "downgrade", "profit falls", "profit drops", "loss widens", "penalty",
        "investigation", "resignation", "bankruptcy", "raid", "probe")
_POS_RE = [re.compile(r"\b" + re.escape(k) + r"\b") for k in _POS]
_NEG_RE = [re.compile(r"\b" + re.escape(k) + r"\b") for k in _NEG]


# Match explicit company names or unambiguous stock symbols only. General market
# headlines are not automatically attributed to every stock.
_NEWS_ALIASES = {
    "RELIANCE": ("Reliance Industries",), "TCS": ("TCS", "Tata Consultancy Services"),
    "INFY": ("Infosys",), "HDFCBANK": ("HDFC Bank",), "ICICIBANK": ("ICICI Bank",),
    "SBIN": ("State Bank of India", "SBI"), "BHARTIARTL": ("Bharti Airtel",),
    "ITC": ("ITC",), "HINDUNILVR": ("Hindustan Unilever",), "LT": ("Larsen & Toubro",),
    "BAJFINANCE": ("Bajaj Finance",), "BAJAJFINSV": ("Bajaj Finserv",),
    "DRREDDY": ("Dr Reddy", "Dr. Reddy"), "SUNPHARMA": ("Sun Pharma",),
    "TATAMOTORS": ("Tata Motors",), "TATASTEEL": ("Tata Steel",),
    "M&M": ("Mahindra & Mahindra",), "AXISBANK": ("Axis Bank",),
    "KOTAKBANK": ("Kotak Mahindra Bank",), "NSEI": (),
    "INDIGO": ("InterGlobe Aviation", "IndiGo"),
    "IDEA": ("Vodafone Idea",), "PAGEIND": ("Page Industries",),
    "BEL": ("Bharat Electronics",), "HAL": ("Hindustan Aeronautics",),
    "POWERGRID": ("Power Grid Corporation", "Power Grid"),
    "COALINDIA": ("Coal India",), "GODREJPROP": ("Godrej Properties",),
    "APOLLOHOSP": ("Apollo Hospitals",), "JUBLFOOD": ("Jubilant FoodWorks",),
    "POLICYBZR": ("Policybazaar", "PB Fintech"),
}
_AMBIGUOUS_SYMBOLS = {"IDEA", "PAGE", "TRENT", "HAL", "BEL", "LT", "ACC", "SAIL", "ONGC"}


def _news_snapshot(symbol: str, news_headlines=()) -> dict:
    base = str(symbol).upper().removesuffix(".NS")
    if base.startswith("^"):
        return {"NewsDataStatus": "Unavailable", "NewsCatalystScore": np.nan, "NewsHeadlines": ""}
    aliases = _NEWS_ALIASES.get(base, ())
    patterns = [re.compile(r"(?<!\w)" + re.escape(a) + r"(?!\w)", re.I) for a in aliases]
    # Case-sensitive ticker fallback is deliberately conservative.
    if len(base) >= 4 and base not in _AMBIGUOUS_SYMBOLS:
        patterns.append(re.compile(r"(?<!\w)" + re.escape(base) + r"(?!\w)"))
    headlines = list(dict.fromkeys(str(h)[:220] for h in news_headlines if any(p.search(str(h)) for p in patterns)))[:8]
    text = " ".join(headlines).lower()
    p = sum(bool(r.search(text)) for r in _POS_RE)
    n = sum(bool(r.search(text)) for r in _NEG_RE)
    return {"NewsDataStatus": "Available — matched public RSS" if headlines else "Unavailable — no matching headline",
            "NewsCatalystScore": max(-2, min(2, p - n)) if headlines else np.nan,
            "NewsHeadlines": " | ".join(headlines[:3])}


def _option_oi_snapshot(symbol: str) -> dict:
    return {**{k: np.nan for k in _OPTION_COLS}, "NearestOptionExpiry": None,
            "OptionChainStatus": "Unavailable — no verified option-chain feed",
            "OptionChainSource": "Unavailable"}


def _market_snapshot() -> dict:
    def go():
        out = {"NiftyReturn3M": np.nan, "MarketRegime": "Unavailable", "IndiaVIX": np.nan, "MarketVolatility": "Unavailable"}
        try:
            h = _daily_history("^NSEI")
            if h is not None and len(h) >= 50:
                c = pd.to_numeric(h["Close"], errors="coerce").dropna()
                r3 = float((c.iloc[-1] / c.iloc[-min(63, len(c))] - 1) * 100)
                sma50 = float(c.tail(50).mean())
                out["NiftyReturn3M"] = r3
                out["MarketRegime"] = ("Bullish" if c.iloc[-1] > sma50 and r3 > 0 else
                                       "Bearish" if c.iloc[-1] < sma50 and r3 < 0 else "Mixed")
        except Exception:
            pass
        try:
            v = _daily_history("^INDIAVIX")
            if v is not None and len(v):
                vix = float(v["Close"].iloc[-1])
                out["IndiaVIX"] = vix
                out["MarketVolatility"] = "Elevated" if vix >= 20 else ("Moderate" if vix >= 13 else "Low")
        except Exception:
            pass
        return out
    return _cached("market", "snapshot|" + _daily_key(), go)


def _symbol_details(symbol: str, sector_ret: float, with_options: bool, news_headlines=()) -> dict:
    """Everything we look up per shortlisted symbol (runs in a worker thread)."""
    stock_ret = _period_return(symbol, "3mo")
    d: Dict[str, Any] = {"StockReturn3M": stock_ret,
                         "StockVsSectorRS3M": stock_ret - sector_ret if np.isfinite(stock_ret) and np.isfinite(sector_ret) else np.nan}
    d.update(_fundamental_snapshot(symbol))
    d.update(_news_snapshot(symbol, news_headlines))
    if with_options:
        d.update(_option_oi_snapshot(symbol))
    return d


# ------------------------------------------------------------------- enrichment
def _col(df: pd.DataFrame, name: str) -> pd.Series:
    return pd.to_numeric(df[name], errors="coerce") if name in df.columns else pd.Series(np.nan, index=df.index)


def _sector_relative_quality(out: pd.DataFrame) -> pd.Series:
    """Percentile composite of growth / ROE / valuation / leverage, ranked within each sector."""
    comps = []
    for col, higher_better in (("RevenueGrowthPct", True), ("EarningsGrowthPct", True), ("ROEPct", True),
                               ("ForwardPE", False), ("DebtToEquity", False)):
        values = _col(out, col)
        ranks = pd.Series(np.nan, index=out.index)
        for _, idxs in out.groupby("Sector").groups.items():
            sub = values.loc[list(idxs)]
            valid = sub.notna() & ((sub > 0) if col in ("ForwardPE", "DebtToEquity") else True)
            if int(valid.sum()) >= 2:
                ranks.loc[sub.index[valid]] = sub.loc[valid].rank(pct=True, ascending=higher_better) * 100
            elif int(valid.sum()) == 1:
                ranks.loc[sub.index[valid]] = 50.0
        comps.append(ranks)
    return pd.concat(comps, axis=1).mean(axis=1, skipna=True).round(1)


def enrich_candidates(df: pd.DataFrame, engine: str, max_detail: Optional[int] = None, *, news_headlines=()) -> pd.DataFrame:
    """Add sector rotation/breadth, stock-vs-sector RS, fundamentals/news and derivatives where applicable."""
    if df is None or df.empty:
        return df
    out = df.copy()
    out["Sector"] = out["Ticker"].map(SECTOR_BY_SYMBOL).fillna("Unclassified")
    sectors = sorted(set(out["Sector"]) - {"Unclassified"})

    # sector proxies + market snapshot in parallel (all cached)
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as ex:
        fut_market = ex.submit(_market_snapshot)
        fut_nifty = ex.submit(_period_return, "^NSEI", "3mo")
        futs = {s: ex.submit(_period_return, SECTOR_PROXY.get(s, "^NSEI"), "3mo") for s in sectors}
        proxy_returns = {s: f.result() for s, f in futs.items()}
        market, nifty_return = fut_market.result(), fut_nifty.result()
    if np.isfinite(market.get("NiftyReturn3M", np.nan)):
        nifty_return = market["NiftyReturn3M"]

    out["MarketRegime"] = market.get("MarketRegime", "Unavailable")
    out["IndiaVIX"] = market.get("IndiaVIX", np.nan)
    out["MarketVolatility"] = market.get("MarketVolatility", "Unavailable")
    out["SectorReturn3M"] = out["Sector"].map(proxy_returns)
    out["NiftyReturn3M"] = nifty_return
    out["SectorVsNifty3M"] = _col(out, "SectorReturn3M") - nifty_return if np.isfinite(nifty_return) else np.nan
    out["SectorDataStatus"] = out["Sector"].map(
        lambda s: "Available" if s in proxy_returns and np.isfinite(proxy_returns[s]) else "Unavailable")

    # breadth of the scanned candidates; missing SMA50 stays missing (v1 turned it into "below")
    close, sma50 = _col(out, "Close"), _col(out, "SMA50")
    above = (close > sma50).astype(float).where(sma50.notna() & close.notna())
    out["StockAbove50DMA"] = above
    sec_breadth = {}
    for s in sectors:
        vals = above[out["Sector"] == s].dropna()
        sec_breadth[s] = (float(vals.mean() * 100), len(vals)) if len(vals) >= 4 else (np.nan, len(vals))
    out["SectorBreadthPct"] = out["Sector"].map({k: v[0] for k, v in sec_breadth.items()})
    out["SectorBreadthSample"] = out["Sector"].map({k: v[1] for k, v in sec_breadth.items()})
    valid_above = above.dropna()
    out["MarketBreadthPct"] = round(float(valid_above.mean() * 100), 1) if len(valid_above) >= 8 else np.nan

    out["FundamentalDataStatus"] = "Unavailable — no verified fundamentals feed"
    for c in _FUND_COLS:
        out[c] = np.nan
    out["NewsDataStatus"] = "Not requested"
    out["OptionChainStatus"] = "Not requested"

    # detail lookups for the leading shortlist only, concurrently
    limit = len(out) if max_detail is None else max(0, int(max_detail))
    rank_col = "TechnicalScore" if "TechnicalScore" in out else "MomentumReturnPct"
    detail_idx = list(out.sort_values(rank_col, ascending=False).head(limit).index)
    with_opts = engine in ("fno_intraday", "fno_positional", "fno_index")
    if with_opts:
        out["OptionChainStatus"] = "Unavailable — no verified option-chain feed"
        for c in _OPTION_COLS:
            out[c] = np.nan
        out["NearestOptionExpiry"] = None
        out["OptionChainSource"] = "Unavailable"
    details: Dict[Any, dict] = {}
    if detail_idx:
        with ThreadPoolExecutor(max_workers=MAX_WORKERS) as ex:
            futs = {i: ex.submit(_symbol_details, str(out.at[i, "Ticker"]),
                                 proxy_returns.get(str(out.at[i, "Sector"]), np.nan), with_opts, news_headlines) for i in detail_idx}
            for i, f in futs.items():
                try:
                    details[i] = f.result(timeout=90)
                except Exception:
                    details[i] = {"FundamentalDataStatus": "Unavailable", "NewsDataStatus": "Unavailable"}
    if details:
        det = pd.DataFrame.from_dict(details, orient="index")
        for c in det.columns:  # one aligned merge per column; looked-up values win, others keep prior value
            new_vals = det[c].reindex(out.index)
            out[c] = new_vals.where(new_vals.notna(), out[c]) if c in out.columns else new_vals
    for c in ("StockVsSectorRS3M", "StockReturn3M"):
        if c not in out.columns:
            out[c] = np.nan

    out["FundamentalQualityScore"] = _sector_relative_quality(out) if engine == "investment" else np.nan

    # ---- factor contribution. Missing data contributes exactly 0.
    score = pd.to_numeric(out.get("TechnicalScore"), errors="coerce").fillna(0).astype(float)
    rs, sec = _col(out, "StockVsSectorRS3M"), _col(out, "SectorVsNifty3M")
    breadth, news = _col(out, "SectorBreadthPct"), _col(out, "NewsCatalystScore")
    mkt_breadth = _col(out, "MarketBreadthPct")
    regime = out["MarketRegime"].astype(str)
    vol = out["MarketVolatility"].astype(str)
    if "Direction" in out.columns:
        dsign = out["Direction"].astype(str).str.upper().map({"LONG": 1.0, "SHORT": -1.0}).fillna(1.0).to_numpy()
    else:
        dsign = np.ones(len(out))

    def tri(s: pd.Series, hi: float, lo: float, up: float, dn: float):
        return np.where(s.notna(), np.where(s > hi, up, np.where(s < lo, dn, 0)), 0)

    score = score + dsign * tri(rs, 0, 0, 5, -5)
    score = score + dsign * tri(sec, 0, 0, 3, -3)
    score = score + dsign * np.where(breadth.notna(), np.where(breadth >= 60, 2, np.where(breadth < 40, -2, 0)), 0)
    score = score + dsign * np.where(news.notna(), news * 2, 0)
    score = score + dsign * np.where(regime.eq("Bullish"), 2, np.where(regime.eq("Bearish"), -3, 0))
    score = score + np.where(vol.eq("Elevated"), -2, 0)
    score = score + dsign * np.where(mkt_breadth.notna(), np.where(mkt_breadth >= 60, 2, np.where(mkt_breadth < 40, -2, 0)), 0)
    out["MarketFactorNote"] = [
        f"Regime={r}; volatility={v}; scanned-universe breadth=" + (f"{b:.1f}%" if np.isfinite(b) else "unavailable")
        for r, v, b in zip(regime.tolist(), vol.tolist(), mkt_breadth.tolist())]

    if engine == "investment":
        fq = _col(out, "FundamentalQualityScore")
        score = np.where(fq.isna(), score, score * 0.80 + fq.fillna(0) * 0.20)
        rg, eg, roe, de = (_col(out, c) for c in ("RevenueGrowthPct", "EarningsGrowthPct", "ROEPct", "DebtToEquity"))
        score = score + np.where(rg.notna(), np.where(rg > 0, 2, -2), 0)
        score = score + np.where(eg.notna(), np.where(eg > 0, 2, -2), 0)
        score = score + np.where(roe.notna(), np.where(roe >= 12, 2, np.where(roe < 0, -2, 0)), 0)
        score = score + np.where(de.notna(), np.where(de > 150, -3, 0), 0)

    out["PrecisionScore"] = pd.Series(np.asarray(score, dtype=float), index=out.index).clip(0, 100).round(1)
    out["PrecisionEvidenceStatus"] = "Available data only; inspect each DataStatus column"
    sort_cols = ["PrecisionScore"] + (["TechnicalScore"] if "TechnicalScore" in out else [])
    out = out.sort_values(sort_cols, ascending=False, na_position="last").reset_index(drop=True)
    out["PrecisionRank"] = np.arange(1, len(out) + 1)
    return out


# -------------------------------------------------------------------- research
def _trend_signal(close: pd.Series) -> pd.Series:
    sma20, sma50 = close.rolling(20).mean(), close.rolling(50).mean()
    d = close.diff()
    gain = d.clip(lower=0).ewm(alpha=1 / 14, adjust=False).mean()
    loss = (-d.clip(upper=0)).ewm(alpha=1 / 14, adjust=False).mean()
    rsi = (100 - 100 / (1 + gain / loss.replace(0, np.nan))).mask((loss == 0) & (gain > 0), 100.0)
    return (close > sma20) & (sma20 > sma50) & rsi.between(50, 70)


def _non_overlapping(signal: np.ndarray, horizon: int) -> np.ndarray:
    """Keep a signal only if the previous kept trade has already ended (no double-counted moves)."""
    keep, free = np.zeros(len(signal), dtype=bool), 0
    for i in np.flatnonzero(signal):
        if i >= free:
            keep[i] = True
            free = i + horizon
    return keep


def backtest_signal_rules(history: pd.DataFrame, horizon: int = 5, min_score: float = 60) -> dict:
    """Chronological sample of a plain trend rule (non-overlapping trades). Indicative only."""
    if history is None or history.empty or "Close" not in history:
        return {"status": "insufficient_data", "trades": 0}
    close = pd.to_numeric(history["Close"], errors="coerce").dropna()
    if len(close) < horizon + 40:
        return {"status": "insufficient_data", "trades": 0}
    fwd = (close.shift(-horizon) / close - 1).to_numpy()
    sig = _trend_signal(close).to_numpy() & np.isfinite(fwd)
    keep = _non_overlapping(sig, horizon)
    outcomes = pd.Series(fwd[keep])
    if outcomes.empty:
        return {"status": "no_signals", "trades": 0}
    return {"status": "evaluated", "trades": int(len(outcomes)),
            "win_rate_pct": round(float((outcomes > 0).mean() * 100), 2),
            "mean_return_pct": round(float(outcomes.mean() * 100), 2),
            "median_return_pct": round(float(outcomes.median() * 100), 2),
            "horizon_bars": horizon,
            "method": "chronological, non-overlapping trades; not walk-forward or cost-adjusted"}


def walk_forward_holdout(history: pd.DataFrame, horizon: int = 5, cost_bps: float = 20.0,
                         train_fraction: float = 0.70) -> dict:
    """Chronological hold-out of a fixed trend rule with round-trip costs; non-overlapping trades."""
    if history is None or history.empty or "Close" not in history:
        return {"status": "insufficient_data", "trades": 0}
    close = pd.to_numeric(history["Close"], errors="coerce")
    fwd = (close.shift(-horizon) / close - 1).to_numpy()
    sig = _trend_signal(close).to_numpy() & np.isfinite(fwd)
    if int(np.isfinite(fwd).sum()) < 30:
        return {"status": "insufficient_data", "trades": 0}
    split = max(1, int(len(close) * train_fraction))
    hold_sig = sig.copy()
    hold_sig[:split] = False
    keep = _non_overlapping(hold_sig, horizon)
    returns = pd.Series(fwd[keep] * 100 - cost_bps / 100)
    if returns.empty:
        return {"status": "no_holdout_signals", "trades": 0, "holdout_bars": int(len(close) - split)}
    gp, gl = float(returns[returns > 0].sum()), float(-returns[returns < 0].sum())
    return {"status": "evaluated", "trades": int(len(returns)),
            "holdout_win_rate_pct": round(float((returns > 0).mean() * 100), 2),
            "mean_net_return_pct": round(float(returns.mean()), 3),
            "profit_factor": round(gp / gl, 3) if gl > 0 else None,
            "holdout_bars": int(len(close) - split), "horizon_bars": horizon,
            "estimated_round_trip_cost_bps": cost_bps,
            "method": "chronological 70/30 holdout; fixed rule; non-overlapping trades; indicative only"}


def backtest_engine_signals(history: pd.DataFrame, timeframe: str = "1d", **kw) -> dict:
    """Replay the REAL entry-candle engine on one symbol's history (next-bar-open entry, stop-first, costs)."""
    import scanner_engine  # local import: avoids any import cycle with the UI module
    summary, trades = scanner_engine.backtest_entries(history, timeframe, **kw)
    summary["trades_table_rows"] = int(len(trades))
    return summary
