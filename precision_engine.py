"""
Incredible Market Terminal — multi-factor precision research engine.

Data policy:
- Uses Yahoo Finance public OHLCV, fundamentals, news and option-chain snapshots where available.
- Missing/unavailable data is explicitly marked; it is never converted into a positive signal.
- TechnicalScore is an evidence score, not a win probability.
- This module does not place trades.
"""
from __future__ import annotations
from typing import Dict, Iterable, List, Optional
import math
import time
import os
import threading
from concurrent.futures import ThreadPoolExecutor
from functools import wraps
from zoneinfo import ZoneInfo
from datetime import datetime, time as clock_time
import pandas as pd
import numpy as np
import yfinance as yf

# Yahoo Finance sector-index proxies; these are market proxies, not official NSE sector breadth feeds.
SECTOR_PROXY = {
    "Information Technology": "^CNXIT",
    "Banking": "^NSEBANK",
    "Financial Services": "^CNXFIN",
    "Automobile": "^CNXAUTO",
    "Pharmaceuticals": "^CNXPHARMA",
    "FMCG": "^CNXFMCG",
    "Metals": "^CNXMETAL",
    "Energy": "^CNXENERGY",
    "Realty": "^CNXREALTY",
    "Healthcare": "^CNXPHARMA",
    "Capital Goods": "^CNXINFRA",
    "Telecom": "^CNXINFRA",
    "Diversified": "^NSEI",
}
SECTOR_BY_SYMBOL = {}
def _map_sector(names, sector):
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
_map_sector("DLF GODREJPROP OBEROIRLTY PRESTIGE PHNX PHOENIXLTD", "Realty")
_map_sector("LT SIEMENS ABB CGPOWER BHEL CUMMINSIND BEL HAL", "Capital Goods")
_map_sector("BHARTIARTL IDEA INDUSTOWER TATACOMM", "Telecom")
_map_sector("ASIANPAINT TITAN TRENT PIDILITIND HAVELLS VOLTAS POLYCAB DIXON DMART", "Diversified")

# Bounded, process-wide cache of public provider snapshots. No user data.
_DETAIL_CACHE = {}
_DETAIL_LOCK = threading.Lock()
_DETAIL_MAX = 512
_IST = ZoneInfo("Asia/Kolkata")


def _market_open():
    now = datetime.now(_IST)
    return now.weekday() < 5 and clock_time(9, 15) <= now.time() < clock_time(15, 30)


def clear_snapshot_cache():
    with _DETAIL_LOCK:
        _DETAIL_CACHE.clear()


def _snapshot_cache(open_ttl, closed_ttl):
    def decorate(fn):
        @wraps(fn)
        def wrapped(*args, **kwargs):
            key = (fn.__name__, args, tuple(sorted(kwargs.items())), _market_open())
            now = time.monotonic()
            with _DETAIL_LOCK:
                hit = _DETAIL_CACHE.get(key)
                if hit and now < hit[0]:
                    return hit[1].copy() if isinstance(hit[1], dict) else hit[1]
            result = fn(*args, **kwargs)
            # Unavailable responses should retry quickly, not poison the cache.
            if isinstance(result, dict):
                valid = bool(result) and not any(v == "Unavailable" for v in result.values() if isinstance(v, str))
            else:
                valid = np.isfinite(result)
            ttl = (open_ttl if key[-1] else closed_ttl) if valid else 10
            with _DETAIL_LOCK:
                if len(_DETAIL_CACHE) >= _DETAIL_MAX:
                    for old in sorted(_DETAIL_CACHE, key=lambda k: _DETAIL_CACHE[k][0])[:64]:
                        _DETAIL_CACHE.pop(old, None)
                _DETAIL_CACHE[key] = (now + ttl, result.copy() if isinstance(result, dict) else result)
            return result
        return wrapped
    return decorate


def _detail_workers():
    return max(1, min(6, int(os.environ.get("IMT_PRECISION_WORKERS", "4"))))


def _safe_float(x):
    try:
        x=float(x)
        return x if math.isfinite(x) else np.nan
    except Exception:
        return np.nan

@_snapshot_cache(15, 180)
def _period_return(symbol: str, period="3mo"):
    try:
        h=yf.Ticker(symbol).history(period=period, auto_adjust=True)
        if h is None or len(h)<10: return np.nan
        return float((h["Close"].iloc[-1]/h["Close"].iloc[0]-1)*100)
    except Exception:
        return np.nan

def _breadth_for_sector(rows: pd.DataFrame, sector: str):
    subset=rows[rows["Sector"]==sector]
    if subset.empty: return np.nan, 0
    vals=pd.to_numeric(subset["StockAbove50DMA"],errors="coerce")
    valid=vals.dropna()
    return (float(valid.mean()*100) if len(valid) else np.nan), int(len(valid))

@_snapshot_cache(120, 300)
def _fundamental_snapshot(symbol: str):
    try:
        info=yf.Ticker(symbol).get_info()
        if not isinstance(info,dict) or not info: return {}
        return {
            "RevenueGrowthPct": _safe_float(info.get("revenueGrowth"))*100,
            "EarningsGrowthPct": _safe_float(info.get("earningsGrowth"))*100,
            "ProfitMarginPct": _safe_float(info.get("profitMargins"))*100,
            "ROEPct": _safe_float(info.get("returnOnEquity"))*100,
            "DebtToEquity": _safe_float(info.get("debtToEquity")),
            "PE": _safe_float(info.get("trailingPE")),
            "ForwardPE": _safe_float(info.get("forwardPE")),
            "PriceToBook": _safe_float(info.get("priceToBook")),
            "FundamentalDataStatus": "Available" if any(k in info for k in ("revenueGrowth","trailingPE","returnOnEquity")) else "Partial",
        }
    except Exception:
        return {"FundamentalDataStatus":"Unavailable"}

@_snapshot_cache(30, 120)
def _news_snapshot(symbol: str):
    try:
        items=yf.Ticker(symbol).news or []
        now=int(time.time())
        headlines=[]
        for item in items[:8]:
            content=item.get("content",item)
            title=content.get("title") or item.get("title")
            if title: headlines.append(str(title)[:220])
        # Conservative keyword flags, not sentiment-model claims.
        text=" ".join(headlines).lower()
        positive=("order win","contract","profit rises","record revenue","upgrade","approval","capacity expansion","buyback","dividend")
        negative=("fraud","default","downgrade","profit falls","loss widens","penalty","investigation","resignation","bankruptcy")
        p=sum(k in text for k in positive); n=sum(k in text for k in negative)
        score=max(-2,min(2,p-n))
        return {"NewsDataStatus":"Available" if headlines else "Unavailable",
                "NewsCatalystScore":score,"NewsHeadlines":" | ".join(headlines[:3])}
    except Exception:
        return {"NewsDataStatus":"Unavailable"}

@_snapshot_cache(15, 120)
def _option_oi_snapshot(symbol: str):
    try:
        t=yf.Ticker(symbol)
        expiries=t.options
        if not expiries: return {"OptionChainStatus":"Unavailable"}
        # nearest expiry with actual chain rows; aggregate calls/puts separately.
        chain=t.option_chain(expiries[0])
        calls=chain.calls; puts=chain.puts
        call_oi=float(pd.to_numeric(calls.get("openInterest"),errors="coerce").fillna(0).sum()) if not calls.empty else 0
        put_oi=float(pd.to_numeric(puts.get("openInterest"),errors="coerce").fillna(0).sum()) if not puts.empty else 0
        pcr=put_oi/call_oi if call_oi>0 else np.nan
        return {"OptionChainStatus":"Available","NearestOptionExpiry":str(expiries[0]),
                "CallOpenInterest":call_oi,"PutOpenInterest":put_oi,"PutCallOIRatio":pcr,
                "OptionChainSource":"Yahoo Finance snapshot; verify exchange accuracy and delay"}
    except Exception:
        return {"OptionChainStatus":"Unavailable"}


@_snapshot_cache(15, 120)
def _market_snapshot():
    """Broad market regime and volatility proxy; values are unavailable if Yahoo does not return them."""
    out={"NiftyReturn3M":np.nan,"MarketRegime":"Unavailable","IndiaVIX":np.nan,"MarketVolatility":"Unavailable"}
    try:
        h=yf.Ticker("^NSEI").history(period="6mo",auto_adjust=True)
        if h is not None and len(h)>=50:
            c=pd.to_numeric(h["Close"],errors="coerce").dropna()
            out["NiftyReturn3M"]=float((c.iloc[-1]/c.iloc[-min(63,len(c))]-1)*100)
            sma50=float(c.tail(50).mean())
            out["MarketRegime"]="Bullish" if c.iloc[-1]>sma50 and out["NiftyReturn3M"]>0 else ("Bearish" if c.iloc[-1]<sma50 and out["NiftyReturn3M"]<0 else "Mixed")
    except Exception:
        pass
    try:
        v=yf.Ticker("^INDIAVIX").history(period="1mo",auto_adjust=True)
        if v is not None and len(v):
            out["IndiaVIX"]=float(v["Close"].iloc[-1])
            out["MarketVolatility"]="Elevated" if out["IndiaVIX"]>=20 else ("Moderate" if out["IndiaVIX"]>=13 else "Low")
    except Exception:
        pass
    return out

def enrich_candidates(df: pd.DataFrame, engine: str, max_detail: Optional[int]=None) -> pd.DataFrame:
    """Add sector rotation/breadth, stock-vs-sector RS, fundamentals/news, and derivatives where applicable."""
    if df is None or df.empty: return df
    out=df.copy()
    out["Sector"]=out["Ticker"].map(SECTOR_BY_SYMBOL).fillna("Unclassified")
    sectors=sorted(set(out["Sector"])-{"Unclassified"})
    proxies = list(dict.fromkeys(SECTOR_PROXY.get(s, "^NSEI") for s in sectors))
    with ThreadPoolExecutor(max_workers=_detail_workers()) as pool:
        market_future = pool.submit(_market_snapshot)
        proxy_values = dict(zip(proxies, pool.map(_period_return, proxies)))
        market = market_future.result()
    proxy_returns = {s: proxy_values[SECTOR_PROXY.get(s, "^NSEI")] for s in sectors}
    # dict.get evaluates its default eagerly; avoid an unnecessary network call.
    nifty_return = market["NiftyReturn3M"] if "NiftyReturn3M" in market else _period_return("^NSEI", "3mo")
    out["MarketRegime"]=market.get("MarketRegime","Unavailable")
    out["IndiaVIX"]=market.get("IndiaVIX",np.nan)
    out["MarketVolatility"]=market.get("MarketVolatility","Unavailable")
    out["MarketBreadthPct"]=np.nan
    out["SectorReturn3M"] = out["Sector"].map(proxy_returns)
    out["NiftyReturn3M"] = nifty_return
    out["SectorVsNifty3M"] = pd.to_numeric(out["SectorReturn3M"],errors="coerce")-nifty_return if np.isfinite(nifty_return) else np.nan
    # Sector breadth is based on the actual scanned universe, not an invented full exchange constituent set.
    out["StockAbove50DMA"]=(pd.to_numeric(out["Close"],errors="coerce")>pd.to_numeric(out.get("SMA50"),errors="coerce")).astype(float)
    breadth={}
    for sector in sectors:
        b,n=_breadth_for_sector(out,sector); breadth[sector]=(b,n)
    out["SectorBreadthPct"]=out["Sector"].map({k:v[0] for k,v in breadth.items()})
    out["SectorBreadthSample"]=out["Sector"].map({k:v[1] for k,v in breadth.items()})
    out["MarketBreadthPct"]=round(float(out["StockAbove50DMA"].mean()*100),1) if len(out) else np.nan
    out["StockVsSectorRS3M"]=np.nan
    out["SectorDataStatus"]=out["Sector"].map(lambda s:"Available" if s in proxy_returns and np.isfinite(proxy_returns[s]) else "Unavailable")
    out["FundamentalDataStatus"]="Pending detail lookup"
    out["NewsDataStatus"]="Not requested"
    out["OptionChainStatus"]="Not requested"
    # Detailed lookups only for the leading shortlist to control latency and public Yahoo throttling.
    detail_limit = len(out) if max_detail is None else max(0, int(max_detail))
    detail_idx=out.sort_values("TechnicalScore" if "TechnicalScore" in out else "MomentumReturnPct",ascending=False).head(detail_limit).index
    # Workers only fetch independent snapshots; DataFrame writes stay on the caller.
    def fetch_detail(symbol):
        stock_ret = _period_return(symbol, "3mo")
        fund = _fundamental_snapshot(symbol)
        news = _news_snapshot(symbol)
        option = _option_oi_snapshot(symbol) if engine in ("fno_intraday", "fno_positional", "fno_index") else {}
        return stock_ret, {**fund, **news, **option}

    symbols = [str(out.at[idx, "Ticker"]) for idx in detail_idx]
    with ThreadPoolExecutor(max_workers=_detail_workers()) as pool:
        for idx, (stock_ret, detail) in zip(detail_idx, pool.map(fetch_detail, symbols)):
            sector = str(out.at[idx, "Sector"])
            sector_ret = proxy_returns.get(sector, np.nan)
            out.at[idx, "StockReturn3M"] = stock_ret
            out.at[idx, "StockVsSectorRS3M"] = stock_ret-sector_ret if np.isfinite(stock_ret) and np.isfinite(sector_ret) else np.nan
            for k, v in detail.items():
                out.at[idx, k] = v
    # Sector-relative fundamental/valuation composite (only for long-horizon investment ranking).
    out["FundamentalQualityScore"] = np.nan
    if engine == "investment":
        components = []
        for col, higher_is_better in [
            ("RevenueGrowthPct", True), ("EarningsGrowthPct", True),
            ("ROEPct", True), ("ForwardPE", False), ("DebtToEquity", False),
        ]:
            values = pd.to_numeric(out.get(col, pd.Series(np.nan, index=out.index)), errors="coerce")
            ranks = pd.Series(np.nan, index=out.index)
            for _, idxs in out.groupby("Sector").groups.items():
                subset = values.loc[list(idxs)]
                valid = subset.notna()
                if col in ("ForwardPE", "DebtToEquity"):
                    valid = valid & (subset > 0)
                if int(valid.sum()) >= 2:
                    ranks.loc[subset.index[valid]] = subset.loc[valid].rank(pct=True, ascending=higher_is_better) * 100
                elif int(valid.sum()) == 1:
                    ranks.loc[subset.index[valid]] = 50.0
            components.append(ranks)
        comp = pd.concat(components, axis=1)
        out["FundamentalQualityScore"] = comp.mean(axis=1, skipna=True).round(1)
    # Engine-specific factor contribution. No missing field is treated as a pass.
    score=pd.to_numeric(out.get("TechnicalScore"),errors="coerce").fillna(0).astype(float)
    rs=pd.to_numeric(out.get("StockVsSectorRS3M"),errors="coerce")
    sec=pd.to_numeric(out.get("SectorVsNifty3M"),errors="coerce")
    breadth=pd.to_numeric(out.get("SectorBreadthPct"),errors="coerce")
    news=pd.to_numeric(out.get("NewsCatalystScore"),errors="coerce")
    # Direction-aware: LONG setups gain from strength, SHORT setups gain from weakness.
    if "Direction" in out.columns:
        dsign = out["Direction"].astype(str).str.upper().map({"LONG":1.0,"SHORT":-1.0}).fillna(1.0).to_numpy()
    else:
        dsign = np.ones(len(out))
    score += dsign * np.where(rs.notna(),np.where(rs>0,5,np.where(rs<0,-5,0)),0)
    score += dsign * np.where(sec.notna(),np.where(sec>0,3,np.where(sec<0,-3,0)),0)
    score += dsign * np.where(breadth.notna(),np.where(breadth>=60,3,np.where(breadth<40,-3,0)),0)
    score += dsign * np.where(news.notna(),news*2,0)
    regime = out.get("MarketRegime", pd.Series("Unavailable", index=out.index)).astype(str)
    volatility = out.get("MarketVolatility", pd.Series("Unavailable", index=out.index)).astype(str)
    market_breadth = pd.to_numeric(out.get("MarketBreadthPct", pd.Series(np.nan, index=out.index)), errors="coerce")
    score += dsign * np.where(regime.eq("Bullish"), 2, np.where(regime.eq("Bearish"), -3, 0))
    score += np.where(volatility.eq("Elevated"), -2, 0)
    score += dsign * np.where(market_breadth.notna(), np.where(market_breadth>=60,2,np.where(market_breadth<40,-2,0)),0)
    out["MarketFactorNote"] = [
        f"Regime={r}; volatility={v}; scanned-universe breadth={b:.1f}%".replace("nan%", "unavailable")
        for r,v,b in zip(regime.tolist(), volatility.tolist(), market_breadth.tolist())
    ]
    if engine=="investment":
        fq=pd.to_numeric(out.get("FundamentalQualityScore"),errors="coerce")
        score = score.where(fq.isna(), score * 0.80 + fq.fillna(score) * 0.20)
        rg=pd.to_numeric(out.get("RevenueGrowthPct"),errors="coerce")
        eg=pd.to_numeric(out.get("EarningsGrowthPct"),errors="coerce")
        roe=pd.to_numeric(out.get("ROEPct"),errors="coerce")
        de=pd.to_numeric(out.get("DebtToEquity"),errors="coerce")
        score += np.where(rg.notna(),np.where(rg>0,2,-2),0)
        score += np.where(eg.notna(),np.where(eg>0,2,-2),0)
        score += np.where(roe.notna(),np.where(roe>=12,2,np.where(roe<0,-2,0)),0)
        score += np.where(de.notna(),np.where(de>150,-3,0),0)
    out["PrecisionScore"]=pd.Series(score,index=out.index).clip(0,100).round(1)
    out["PrecisionEvidenceStatus"]="Available data only; inspect each DataStatus column"
    out=out.sort_values(["PrecisionScore","TechnicalScore"],ascending=False,na_position="last").reset_index(drop=True)
    out["PrecisionRank"]=np.arange(1,len(out)+1)
    return out

def backtest_signal_rules(history: pd.DataFrame, horizon: int=5, min_score: float=60) -> dict:
    """Simple chronological hold-out evaluation for the base technical score; not a production walk-forward test."""
    if history is None or history.empty or "Close" not in history:
        return {"status":"insufficient_data","trades":0}
    close=pd.to_numeric(history["Close"],errors="coerce").dropna()
    if len(close)<horizon+40: return {"status":"insufficient_data","trades":0}
    sma20=close.rolling(20).mean(); sma50=close.rolling(50).mean()
    rsi_delta=close.diff(); gain=rsi_delta.clip(lower=0).ewm(alpha=1/14,adjust=False).mean()
    loss=(-rsi_delta.clip(upper=0)).ewm(alpha=1/14,adjust=False).mean()
    rsi=100-100/(1+gain/loss.replace(0,np.nan))
    # Entry at close when price > SMA20 and SMA20 > SMA50 and RSI 50-70.
    signal=(close>sma20)&(sma20>sma50)&(rsi.between(50,70))
    fwd=close.shift(-horizon)/close-1
    outcomes=fwd[signal].dropna()
    if outcomes.empty: return {"status":"no_signals","trades":0}
    wins=int((outcomes>0).sum())
    return {"status":"evaluated","trades":int(len(outcomes)),"win_rate_pct":round(wins/len(outcomes)*100,2),
            "mean_return_pct":round(float(outcomes.mean()*100),2),
            "median_return_pct":round(float(outcomes.median()*100),2),
            "horizon_bars":horizon,"method":"chronological signal sample; not walk-forward or cost-adjusted"}


def walk_forward_holdout(history: pd.DataFrame, horizon: int=5, cost_bps: float=20.0,
                         train_fraction: float=0.70) -> dict:
    """Chronological holdout evaluation of a simple trend/momentum rule with estimated round-trip costs."""
    if history is None or history.empty or "Close" not in history:
        return {"status":"insufficient_data","trades":0}
    d=history.copy()
    close=pd.to_numeric(d["Close"],errors="coerce")
    sma20=close.rolling(20).mean(); sma50=close.rolling(50).mean()
    delta=close.diff()
    gain=delta.clip(lower=0).ewm(alpha=1/14,adjust=False).mean()
    loss=(-delta.clip(upper=0)).ewm(alpha=1/14,adjust=False).mean()
    rsi=100-100/(1+gain/loss.replace(0,np.nan))
    signal=(close>sma20)&(sma20>sma50)&rsi.between(50,70)
    fwd=close.shift(-horizon)/close-1
    valid=pd.DataFrame({"signal":signal,"return":fwd}).dropna()
    if len(valid)<30: return {"status":"insufficient_data","trades":0}
    split=max(1,int(len(valid)*train_fraction))
    hold=valid.iloc[split:]
    returns=hold.loc[hold["signal"],"return"]*100 - (cost_bps/100)
    if returns.empty: return {"status":"no_holdout_signals","trades":0,"holdout_bars":len(hold)}
    wins=int((returns>0).sum())
    gross_profit=float(returns[returns>0].sum())
    gross_loss=float(-returns[returns<0].sum())
    return {"status":"evaluated","trades":int(len(returns)),
            "holdout_win_rate_pct":round(wins/len(returns)*100,2),
            "mean_net_return_pct":round(float(returns.mean()),3),
            "profit_factor":round(gross_profit/gross_loss,3) if gross_loss>0 else None,
            "holdout_bars":int(len(hold)),"horizon_bars":horizon,
            "estimated_round_trip_cost_bps":cost_bps,
            "method":"chronological 70/30 holdout; fixed technical rule; no parameter fitting; indicative only"}
