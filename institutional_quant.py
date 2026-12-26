"""Independent, experimental OHLCV research model. Not FII/DII identity, order flow,
exchange VWAP, executable option premium, fundamental valuation or returns forecast.
No data downloads, orders, or changes to existing scanner gates/priority.
All features use completed bars supplied by scanner_engine.
"""
from __future__ import annotations
import numpy as np
import pandas as pd

IST = "Asia/Kolkata"
COLS = ["Open", "High", "Low", "Close", "Volume"]
MINUTES = {"5m":5,"10m":10,"15m":15,"30m":30,"1h":60,"4h":240}

def _valid(d):
    try:
        if d is None or d.empty or not set(COLS).issubset(d.columns): return None
        if not d.index.is_monotonic_increasing or d.index.has_duplicates: return None
        x = d[COLS].apply(pd.to_numeric, errors="coerce")
        idx = pd.DatetimeIndex(x.index)
        x.index = idx.tz_localize(IST) if idx.tz is None else idx.tz_convert(IST)
        a = x.to_numpy(dtype=float)
        o,h,l,c,v = a.T
        good = np.isfinite(a).all(axis=1) & (l>0) & (h>=np.maximum(o,c)) & (l<=np.minimum(o,c)) & (h>=l) & (v>0)
        if not good.all(): return None
        return x
    except (TypeError, ValueError, OverflowError):
        return None

def _clip(x, lo=0., hi=1.):
    return float(np.clip(x,lo,hi))

def _pressure(x):
    a=x.to_numpy(float);o,h,l,c,v=a.T
    # Signed candle-body * volume is only a proxy, not aggressor-side volume.
    body=np.divide(c-o,h-l,out=np.zeros_like(c),where=h>l)
    return float(np.dot(body,v)/v.sum())

def trading_observation(d, tf, sector=None):
    """Return factual features and independent Watch/Expansion candidate or a
    Not qualified observation. Strict same-slot historical baseline for intraday;
    periodic candles use the previous 20 bars. No fallback RVOL or forward data.
    """
    if tf not in {*MINUTES,"1d","1w","1mo"}: return None
    d=_valid(d)
    if d is None: return None
    now=d.iloc[-1]; t=d.index[-1]
    prior=d.iloc[:-1]
    intraday=tf in MINUTES
    if intraday:
        m=MINUTES[tf]
        start=t.normalize()+pd.Timedelta(hours=9,minutes=15)
        end=t.normalize()+pd.Timedelta(hours=15,minutes=30)
        if t.weekday()>=5 or not start<=t<end or (t-start).total_seconds()%(m*60): return None
        today=d.loc[d.index.normalize()==t.normalize()]
        # Full observed session through the final bar; do not bridge missing bars.
        if not today.index.equals(pd.date_range(start,t,freq=f"{m}min")): return None
        hist=prior.loc[(prior.index.normalize()<t.normalize()) &
                       (prior.index.hour==t.hour) & (prior.index.minute==t.minute)].tail(20)
        if len(hist)<5 or hist.index.normalize().has_duplicates: return None
        previous_day=prior.loc[prior.index.normalize()<t.normalize()]
        if previous_day.empty: return None
        prev_t=previous_day.index[-1]
        if min(prev_t+pd.Timedelta(minutes=m),prev_t.normalize()+pd.Timedelta(hours=15,minutes=30)).time().isoformat()!="15:30:00": return None
        prev_close=float(previous_day.iloc[-1].Close)
        if abs(float(now.Close)/prev_close-1)>.07: return None
        base=today.iloc[:-1].tail(3)
        typ=(today.High+today.Low+today.Close)/3
        vwap=float((typ*today.Volume).sum()/today.Volume.sum())
        # During a first candle, no pre-candle local pressure is available.
        min_value=1_000_000*min(m,(end-t).total_seconds()/60)
    else:
        hist=prior.tail(20)
        if len(hist)<20: return None
        base=prior.tail(3);vwap=None
        min_value=10_000_000
    # Price * volume is a rupee notional proxy, not official traded turnover.
    typ=(hist.High+hist.Low+hist.Close)/3
    med_value=float((typ*hist.Volume).median())
    med_range=float(((hist.High-hist.Low)/hist.Open).median())
    if med_value<=0 or med_range<=0: return None
    o,h,l,c,v=(float(now[k]) for k in COLS)
    value=(h+l+c)/3*v
    width=h-l
    body=abs(c-o)/width if width>0 else 0.
    move=(c/o-1)*100
    rvol=v/float(hist.Volume.median())
    rv=value/med_value
    range_rel=(width/o)/med_range
    prior_pressure=_pressure(base) if len(base)==3 else None
    compression=float(((base.High-base.Low)/base.Open).median()/med_range) if len(base)==3 else None
    pressure=_pressure(pd.concat([base, d.iloc[-1:]])) if len(base)==3 else None
    level_h=float(base.High.max()) if len(base) else None
    level_l=float(base.Low.min()) if len(base) else None
    sector_delta=None
    if sector and int(sector.get("peers",0))>=3:
        try:
            z=float(sector["stock_bar"])-float(sector["sec_bar"])
            if np.isfinite(z):sector_delta=z
        except (KeyError,TypeError,ValueError):pass
    out={"side":None,"stage":"Not qualified","score":None,"move_pct":round(move,3),
         "body_pct":round(body*100,1),"slot_rvol":round(rvol,3),"relative_value":round(rv,3),
         "value_cr_proxy":round(value/1e7,3),"relative_range":round(range_rel,3),
         "prior_pressure":None if prior_pressure is None else round(prior_pressure,3),
         "compression":None if compression is None else round(compression,3),
         "sector_relative_pp":None if sector_delta is None else round(sector_delta,3),
         "vwap_proxy":None if vwap is None else round(vwap,3), "baseline_bars":len(hist)}
    if value<min_value or not 0<width/o<=.07: return out
    for s in (1,-1):
        cp=(c-l)/width if s==1 else (h-c)/width
        level=level_h if s==1 else level_l
        vwap_ok=vwap is None or s*(c-vwap)>0
        breakout=level is None or s*(c-level)>0
        # First candle may qualify through its own opening-to-close impulse,
        # not its overnight gap. Later candles must break the prior local range.
        opening=intraday and len(base)==0
        pre_move=s*(float(base.Close.iloc[-1])/float(base.Open.iloc[0])-1) if len(base) else 0
        not_chasing=pre_move<=1.8*med_range
        strong=(s*move>0 and body>=.70 and cp>=.80 and range_rel>=1.2 and
                rv>=1.25 and rvol>=1.1 and vwap_ok and not_chasing and
                (opening or (len(base)>=1 and breakout)))
        # A watch is not an entry. Requires three preceding bars, pressure and
        # compression, plus activity AND proximity to the unbroken local level.
        watch=(len(base)==3 and prior_pressure is not None and s*prior_pressure>=.20
               and pressure is not None and s*pressure>=.25 and compression<=.90
               and .0<=s*(level-c)<=.35*o*med_range and rv>=1.15 and rvol>=1.05
               and vwap_ok and not_chasing and s*move>0)
        if not (strong or watch):continue
        # Directionally symmetric score. Frozen proposed weights, not probability.
        score=25*body+15*cp+20*_clip(rv/2.5)+15*_clip(range_rel/2.0)
        score+=10*_clip(s*pressure if pressure is not None else 0)
        score+=10*_clip((1.2-compression)/.7) if compression is not None else 0
        if sector_delta is not None:score+=5*_clip(s*sector_delta/0.5,-1,1)
        out.update(side="LONG" if s==1 else "SHORT",stage="Expansion" if strong else "Watch",
                   score=round(_clip(score,0,100),2))
        return out
    return out

def investment_observation(d):
    """Price-only multi-factor research: 6–1 and 3–1 month price momentum
    (126/63 trading sessions, skip newest 21), 60-session volatility and
    drawdown, 20-session representative traded value. Raw or adjusted source
    depends on provider; no fundamentals or total-return claim.
    """
    d=_valid(d)
    if d is None or len(d)<127:return None
    d=d.tail(127)
    if d.index.normalize().has_duplicates:return None
    c=d.Close
    ret=c.pct_change().dropna()
    # Reject unusually large price jumps pending corporate-action review.
    if ret.abs().max()>.20:return None
    vol=float(ret.tail(60).std(ddof=1)*np.sqrt(252))
    if not np.isfinite(vol) or vol<=0:return None
    recent=c.tail(61)
    dd=float((recent/recent.cummax()-1).min())
    liq=float((((d.High+d.Low+d.Close)/3)*d.Volume).tail(20).median())
    if liq<10_000_000:return None
    return {"momentum_6_1_pct":float((c.iloc[-22]/c.iloc[-127]-1)*100),
            "momentum_3_1_pct":float((c.iloc[-22]/c.iloc[-64]-1)*100),
            "annualized_vol_pct":vol*100,"drawdown_60_pct":dd*100,
            "median_value_cr_proxy":liq/1e7,"close":float(c.iloc[-1])}

def rank_trading(rows):
    """Separate model result; never changes default scanner rank."""
    selected=[dict(r) for r in rows if r.get("stage") in {"Expansion","Watch"}]
    selected.sort(key=lambda r:(r["stage"]!="Expansion",-r["score"],r["ticker"]))
    return [dict(r,rank=i) for i,r in enumerate(selected,1)]

def rank_investment(rows):
    """Cross-sectional percentiles; only comparable verified current observations.
    Minimum ten stocks. No quality/value factor imputation.
    """
    if len(rows)<10:return []
    f=pd.DataFrame(rows)
    risk=f["annualized_vol_pct"]
    score=(.40*(f["momentum_6_1_pct"]/risk).rank(pct=True)+
           .20*(f["momentum_3_1_pct"]/risk).rank(pct=True)+
           .20*(-risk).rank(pct=True)+
           .10*f["drawdown_60_pct"].rank(pct=True)+
           .10*f["median_value_cr_proxy"].rank(pct=True))
    f["score"]=(score*100).round(2)
    f=f.sort_values(["score","ticker"],ascending=[False,True],kind="stable")
    return [dict({k:round(v,3) if isinstance(v,float) else v for k,v in r.items()},rank=i)
            for i,r in enumerate(f.to_dict("records"),1)]

# Separate horizons; these are research weights, not calibrated probabilities.
HYBRID_WEIGHTS = {"intraday": (80,15,5), "positional": (65,20,15),
                  "investment": (40,15,45)}

def investment_context(rows):
    """Cross-sectional, direction-aware daily factor ranks.
    Invert only directional momentum for shorts, not liquidity/volatility/drawdown.
    No ranking when fewer than ten comparable unique securities are available.
    """
    if len(rows)<10: return {}
    f=pd.DataFrame(rows).drop_duplicates("ticker",keep=False)
    fields=["momentum_6_1_pct","momentum_3_1_pct","annualized_vol_pct",
            "drawdown_60_pct","median_value_cr_proxy"]
    if not set(fields).issubset(f): return {}
    f[fields]=f[fields].apply(pd.to_numeric,errors="coerce")
    f=f.loc[np.isfinite(f[fields]).all(axis=1)&f.annualized_vol_pct.gt(0)&f.median_value_cr_proxy.gt(0)]
    if len(f)<10:return {}
    risk=f.annualized_vol_pct
    m6=f.momentum_6_1_pct/risk; m3=f.momentum_3_1_pct/risk
    nondirectional=.20*(-risk).rank(pct=True)+.10*f.drawdown_60_pct.rank(pct=True)+.10*f.median_value_cr_proxy.rank(pct=True)
    long=100*(.40*m6.rank(pct=True)+.20*m3.rank(pct=True)+nondirectional)
    short=100*(.40*(-m6).rank(pct=True)+.20*(-m3).rank(pct=True)+nondirectional)
    return {t:(float(a),float(b)) for t,a,b in zip(f.ticker,long,short)}

def hybrid_rank(frame, trading_rows, investing_rows, *, horizon, timeframe):
    """Reorder only already-eligible candidates within their original priority.
    No new entries, exits, or option validation. No cross-timeframe pooling.
    Missing evidence is marked absent and cannot introduce a bonus.
    Confirmed opposite institutional expansion supplies contrary evidence;
    a watch cannot demote an existing confirmed opposite-side signal.
    """
    if frame is None or frame.empty or "TechnicalScore" not in frame or "Ticker" not in frame:return frame
    if horizon not in HYBRID_WEIGHTS: raise ValueError("Unknown ranking horizon")
    if "Timeframe" in frame and not frame.Timeframe.astype(str).eq(timeframe).all():
        raise ValueError("Cannot combine different candle timeframes")
    df=frame.copy().reset_index(drop=True)
    def numeric(name,default=0):
        return pd.to_numeric(df.get(name,pd.Series(default,index=df.index)),errors="coerce").replace([np.inf,-np.inf],np.nan)
    trading={r["ticker"]:r for r in trading_rows if r.get("stage") in {"Expansion","Watch"}}
    investing=investment_context(investing_rows)
    # Original 5m priority and tier/spike still precede combined evidence.
    accel=numeric("AccelerationPriority").fillna(0)
    base=numeric("TechnicalScore").clip(0,100)
    a=numeric("AccelerationScore",np.nan).clip(0,100)
    if horizon!="investment":base=a.where(accel.gt(0)&a.notna(),base)
    wt, wq, wi=HYBRID_WEIGHTS[horizon]
    combined=[]; qvalues=[]; ivalues=[]; coverage=[]
    for i,r in df.iterrows():
        b=base.iloc[i]; q=None; inv=None
        direction="LONG" if horizon=="investment" else str(r.get("Direction","")).upper()
        if direction not in ("LONG","SHORT"): direction=""
        tr=trading.get(r.Ticker)
        if tr and direction:
            try:
                ts=float(tr.get("score"))
                if np.isfinite(ts) and 0<=ts<=100:
                    if tr.get("side")==direction:q=ts
                    elif tr.get("stage")=="Expansion" and tr.get("side") in ("LONG","SHORT"):q=0.
            except (TypeError,ValueError):pass
        if direction and r.Ticker in investing:
            inv=investing[r.Ticker][direction=="SHORT"]
        # Missing components leave the original score as fallback; this is
        # exactly equivalent to allocating their weight back to the baseline.
        score=float(b) if np.isfinite(b) else np.nan
        if np.isfinite(score):
            if q is not None:score+=wq/100*(q-b)
            if inv is not None:score+=wi/100*(inv-b)
        combined.append(round(score,4) if np.isfinite(score) else np.nan)
        qvalues.append(q);ivalues.append(inv)
        coverage.append("Both models" if q is not None and inv is not None else
                        "Trading model" if q is not None else
                        "Investment context" if inv is not None else "Original only")
    df["CombinedRankScore"]=combined;df["QuantTradingScore"]=qvalues
    df["QuantInvestmentScore"]=ivalues;df["CombinedEvidence"]=coverage
    # Keep the original rank on ties, including unavailable-score rows.
    df["_original_order"]=np.arange(len(df))
    df["_accel"]=accel if horizon!="investment" else 0
    df["_tier"]=numeric("PremiumTier").fillna(0).where(accel.eq(0),0) if horizon!="investment" else 0
    df["_spike"]=numeric("MomentumSpike").fillna(0).where(accel.eq(0),0) if horizon!="investment" else 0
    if any(x is not None for x in qvalues+ivalues):
        df=df.sort_values(["_accel","_tier","_spike","CombinedRankScore","_original_order"],
                      ascending=[False,False,False,False,True],na_position="last",kind="stable")
    df=df.drop(columns=["_original_order","_accel","_tier","_spike"]).reset_index(drop=True)
    df["QualityRank"]=np.arange(1,len(df)+1)
    return df
