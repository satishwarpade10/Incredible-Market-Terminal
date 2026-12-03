"""
Incredible Market Terminal - multi-factor precision research engine (v2).

Data policy (unchanged):
- Yahoo Finance public OHLCV, fundamentals, news and option-chain snapshots where available.
- Missing/unavailable data is explicitly marked; it is NEVER converted into a positive OR negative signal.
- TechnicalScore is an evidence score, not a win probability. This module does not place trades.

Public API (unchanged, drop-in): enrich_candidates, backtest_signal_rules, walk_forward_holdout
New: backtest_engine_signals (replays the real entry-candle engine, see scanner_engine.backtest_entries)

What changed vs v1 (see CHANGES.md):
  * Per-symbol lookups (3M return, fundamentals, news, options) run in a thread pool and are
    TTL-cached: 30 symbols x 4 sequential Yahoo calls was minutes; now seconds, and reruns are free.
  * BUG: StockAbove50DMA was 0 (not NaN) when SMA50 was missing, so missing data pushed breadth to 0%
    and penalised LONG setups. Missing now stays missing.
  * Breadth is computed over the scanned *candidates* (not the whole sector), so it is circular
    evidence; it now needs >=4 samples and carries a smaller weight (+/-2).
  * News keywords use word boundaries ("contract" no longer matches "contraction").
  * Row-by-row .at[] assignment of mixed types (dtype-upcast errors on pandas 2.x/3) replaced by one merge.
  * backtest_signal_rules / walk_forward_holdout used overlapping forward windows (the same move was
    counted several times). Trades are now non-overlapping.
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
import yfinance as yf

MAX_WORKERS = 6
CACHE_TTL = {"ret": 900, "fund": 6 * 3600, "news": 900, "opt": 900, "market": 600}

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
        if len(_cache) > 4000:  # crude bound
            _cache.clear()
        _cache[k] = (now, val)
    return val


# ----------------------------------------------------------------- sector maps
# Yahoo index proxies; market proxies, not official NSE sector breadth feeds.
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
def _period_return(symbol: str, period: str = "3mo") -> float:
    def go():
        try:
            h = yf.Ticker(symbol).history(period=period, auto_adjust=True)
            if h is None or len(h) < 10:
                return np.nan
            c = pd.to_numeric(h["Close"], errors="coerce").dropna()
            return float((c.iloc[-1] / c.iloc[0] - 1) * 100) if len(c) >= 10 else np.nan
        except Exception:
            return np.nan
    return _cached("ret", f"{symbol}|{period}", go)


def _fundamental_snapshot(symbol: str) -> dict:
    def go():
        try:
            info = yf.Ticker(symbol).get_info()
            if not isinstance(info, dict) or not info:
                return {"FundamentalDataStatus": "Unavailable"}
            keys = ("revenueGrowth", "trailingPE", "returnOnEquity")
            return {
                "RevenueGrowthPct": _pct(info.get("revenueGrowth")),
                "EarningsGrowthPct": _pct(info.get("earningsGrowth")),
                "ProfitMarginPct": _pct(info.get("profitMargins")),
                "ROEPct": _pct(info.get("returnOnEquity")),
                "DebtToEquity": _safe_float(info.get("debtToEquity")),
                "PE": _safe_float(info.get("trailingPE")),
                "ForwardPE": _safe_float(info.get("forwardPE")),
                "PriceToBook": _safe_float(info.get("priceToBook")),
                "FundamentalDataStatus": "Available" if all(info.get(k) is not None for k in keys) else "Partial",
            }
        except Exception:
            return {"FundamentalDataStatus": "Unavailable"}
    return _cached("fund", symbol, go)


_POS = ("order win", "contract win", "wins contract", "profit rises", "profit jumps", "record revenue",
        "upgrade", "approval", "capacity expansion", "buyback", "dividend")
_NEG = ("fraud", "default", "downgrade", "profit falls", "profit drops", "loss widens", "penalty",
        "investigation", "resignation", "bankruptcy", "raid", "probe")
_POS_RE = [re.compile(r"\b" + re.escape(k) + r"\b") for k in _POS]
_NEG_RE = [re.compile(r"\b" + re.escape(k) + r"\b") for k in _NEG]


def _news_snapshot(symbol: str) -> dict:
    def go():
        try:
            items = yf.Ticker(symbol).news or []
            headlines = []
            for item in items[:8]:
                content = item.get("content", item) if isinstance(item, dict) else {}
                title = content.get("title") or (item.get("title") if isinstance(item, dict) else None)
                if title:
                    headlines.append(str(title)[:220])
            text = " ".join(headlines).lower()
            p = sum(bool(r.search(text)) for r in _POS_RE)
            n = sum(bool(r.search(text)) for r in _NEG_RE)
            return {"NewsDataStatus": "Available" if headlines else "Unavailable",
                    "NewsCatalystScore": max(-2, min(2, p - n)) if headlines else np.nan,
                    "NewsHeadlines": " | ".join(headlines[:3])}
        except Exception:
            return {"NewsDataStatus": "Unavailable"}
    return _cached("news", symbol, go)


def _option_oi_snapshot(symbol: str) -> dict:
    def go():
        try:
            t = yf.Ticker(symbol)
            expiries = t.options
            if not expiries:
                return {"OptionChainStatus": "Unavailable"}
            chain = t.option_chain(expiries[0])
            calls, puts = chain.calls, chain.puts
            oi = lambda x: float(pd.to_numeric(x.get("openInterest"), errors="coerce").fillna(0).sum()) if x is not None and not x.empty else 0.0
            call_oi, put_oi = oi(calls), oi(puts)
            return {"OptionChainStatus": "Available", "NearestOptionExpiry": str(expiries[0]),
                    "CallOpenInterest": call_oi, "PutOpenInterest": put_oi,
                    "PutCallOIRatio": put_oi / call_oi if call_oi > 0 else np.nan,
                    "OptionChainSource": "Yahoo Finance snapshot; verify exchange accuracy and delay"}
        except Exception:
            return {"OptionChainStatus": "Unavailable"}
    return _cached("opt", symbol, go)


def _market_snapshot() -> dict:
    def go():
        out = {"NiftyReturn3M": np.nan, "MarketRegime": "Unavailable", "IndiaVIX": np.nan, "MarketVolatility": "Unavailable"}
        try:
            h = yf.Ticker("^NSEI").history(period="6mo", auto_adjust=True)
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
            v = yf.Ticker("^INDIAVIX").history(period="1mo", auto_adjust=True)
            if v is not None and len(v):
                vix = float(v["Close"].iloc[-1])
                out["IndiaVIX"] = vix
                out["MarketVolatility"] = "Elevated" if vix >= 20 else ("Moderate" if vix >= 13 else "Low")
        except Exception:
            pass
        return out
    return _cached("market", "snapshot", go)


def _symbol_details(symbol: str, sector_ret: float, with_options: bool) -> dict:
    """Everything we look up per shortlisted symbol (runs in a worker thread)."""
    stock_ret = _period_return(symbol, "3mo")
    d: Dict[str, Any] = {"StockReturn3M": stock_ret,
                         "StockVsSectorRS3M": stock_ret - sector_ret if np.isfinite(stock_ret) and np.isfinite(sector_ret) else np.nan}
    d.update(_fundamental_snapshot(symbol))
    d.update(_news_snapshot(symbol))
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


def enrich_candidates(df: pd.DataFrame, engine: str, max_detail: Optional[int] = None) -> pd.DataFrame:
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

    out["FundamentalDataStatus"] = "Pending detail lookup"
    out["NewsDataStatus"] = "Not requested"
    out["OptionChainStatus"] = "Not requested"

    # detail lookups for the leading shortlist only, concurrently
    limit = len(out) if max_detail is None else max(0, int(max_detail))
    rank_col = "TechnicalScore" if "TechnicalScore" in out else "MomentumReturnPct"
    detail_idx = list(out.sort_values(rank_col, ascending=False).head(limit).index)
    with_opts = engine in ("fno_intraday", "fno_positional", "fno_index")
    details: Dict[Any, dict] = {}
    if detail_idx:
        with ThreadPoolExecutor(max_workers=MAX_WORKERS) as ex:
            futs = {i: ex.submit(_symbol_details, str(out.at[i, "Ticker"]),
                                 proxy_returns.get(str(out.at[i, "Sector"]), np.nan), with_opts) for i in detail_idx}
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
