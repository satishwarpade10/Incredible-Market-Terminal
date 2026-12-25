"""Pilot 5-minute acceleration screening. NSE cash OHLCV; bar OPEN timestamps.
Research thresholds only, no orders or extra data requests.
"""
from __future__ import annotations
import numpy as np
import pandas as pd

IST = "Asia/Kolkata"
COLS = ["Open", "High", "Low", "Close", "Volume"]
FIELDS = ("AccelerationPriority", "AccelerationMode", "AccelerationScore",
          "AccelerationLocalRVOL", "AccelerationSlotRVOL", "AccelerationValueCr",
          "AccelerationMovePct", "AccelerationWindowMin", "AccelerationSignalIST",
          "WatchOnly", "AccelerationVWAPProxy", "AccelerationTrigger", "AccelerationInvalidation")

def _candidate(a, i, prior_close):
    # Only reads bars at or before i.
    if i < 8:
        return None
    o,h,l,c,v = a[i]
    prev = a[i-1,3]
    rng = h-l
    if rng <= 0 or abs(c/prior_close-1)*100 > 7 or rng/l*100 > 7:
        return None
    hist = a[max(0,i-20):i]
    local = v / hist[:,4].mean()
    value = (h+l+c)/3*v/1e7  # proxy, not exchange turnover
    if value < 0.5 or local < 0.5:
        return None
    atr = np.mean(a[max(0,i-14):i,1]-a[max(0,i-14):i,2])
    if atr <= 0:
        return None
    session = a[:i+1]
    vwap = np.sum(session[:,4]*np.mean(session[:,1:4],axis=1))/session[:,4].sum()
    body = abs(c-o)/rng
    prev4 = a[i-4:i]
    hi,lo = prev4[:,1].max(),prev4[:,2].min()
    for side,sign in (("LONG",1),("SHORT",-1)):
        cp = (c-l)/rng if sign==1 else (h-c)/rng
        if sign*(c-o)<=0 or sign*(c-vwap)<=0:
            continue
        moves = [(w*5, sign*(c/a[i-w,3]-1)*100) for w in (4,6,8) if i>=w]
        mins, move = max(moves,key=lambda p:p[1])
        bar_move = sign*(c/prev-1)*100
        break_level = hi if sign==1 else lo
        breakout = sign*(c-break_level)>0
        impulse = bar_move >= .25 and sign*(c-prev) >= .65*atr
        early = bar_move <= 2.5 and move <= 3.5
        recent = a[i-2:i+1]
        earlier = a[i-8:i-2]
        pressure = recent[:,4].mean()/earlier[:,4].mean()
        gradual = local >= 1.25 and pressure >= 1.4 and (
            np.sum(sign*np.diff(a[i-3:i+1,3])>0)>=2)
        strong = (breakout and early and impulse and move>=.45 and body>=.60 and cp>=.75
                  and value>=1 and (local>=1.8 or gradual))
        dry = a[i-1,4] <= .70 * a[i-4:i-1,4].max()
        reclaim = c>=a[i-1,1] if sign==1 else c<=a[i-1,2]
        width = hi-lo
        near = 0 <= sign*(break_level-c) <= 2.0*atr
        watch = (not breakout and dry and reclaim and near and width<=3.5*atr
                 and .5<=local<=2.0 and body>=.40 and cp>=.60
                 and bar_move<=.60 and move<=1.5)
        if not (strong or watch):
            continue
        priority = 2 if strong else 1
        score = (60 if strong else 42) + 12*body + 10*cp + min(local,4)*3 + min(move,2)*5
        return dict(Direction=side, AccelerationPriority=priority,
                    AccelerationMode=("EARLY MOMENTUM" if strong else "PRE-SPIKE WATCH"),
                    AccelerationScore=round(min(score,99),1),
                    AccelerationLocalRVOL=round(local,2),
                    AccelerationValueCr=round(value,2),
                    AccelerationMovePct=round(move,2), AccelerationWindowMin=mins,
                    WatchOnly=int(not strong), AccelerationVWAPProxy=round(vwap,2),
                    AccelerationTrigger=round(break_level,2),
                    AccelerationInvalidation=round(l if sign==1 else h,2))
    return None

def _opening_candidate(a, i, prior_close, slot_rvol):
    """First seven completed 5m candles (09:20–09:50), actual same-slot history required."""
    if not 0 <= i <= 6 or not np.isfinite(slot_rvol) or slot_rvol < 1.35:
        return None
    o,h,l,c,v = a[i]; rng=h-l
    if rng<=0 or rng/l*100>7 or abs(c/prior_close-1)*100>7 or abs(c-o)/rng<.65:
        return None
    value=(h+l+c)/3*v/1e7
    if value<1: return None
    session=a[:i+1]
    vwap=np.sum(session[:,4]*np.mean(session[:,1:4],axis=1))/session[:,4].sum()
    for side,sign in (("LONG",1),("SHORT",-1)):
        movement=sign*(c/o-1)*100
        cp=(c-l)/rng if sign==1 else (h-c)/rng
        if not .25<=movement<=2.5 or cp<.80 or sign*(c-vwap)<=0: continue
        # For the opening candle use the actual open, not the overnight gap.
        previous=a[max(0,i-3):i]
        trigger=o if i==0 else (previous[:,1].max() if sign==1 else previous[:,2].min())
        if sign*(c-trigger)<=0: continue
        if i>=2 and sign*(previous[-1,3]/previous[0,0]-1)*100>.65: continue
        local=v/previous[:,4].mean() if i else np.nan
        return dict(Direction=side, AccelerationPriority=3, AccelerationMode="OPENING SOLID BODY 5m",
                    AccelerationScore=round(min(99,60+20*abs(c-o)/rng+10*cp+3*min(slot_rvol,3)),1),
                    AccelerationLocalRVOL=round(local,2), AccelerationValueCr=round(value,2),
                    AccelerationMovePct=round(movement,2), AccelerationWindowMin=5, WatchOnly=0,
                    AccelerationVWAPProxy=round(vwap,2), AccelerationTrigger=round(trigger,2),
                    AccelerationInvalidation=round(l if sign==1 else h,2))
    return None


def latest_acceleration(df, tf="5m", now=None, *, prior_close=None):
    """Return current candidate at captured cutoff; previous close may be given for offline replay.
    Otherwise use previous session final 5m close (proxy, only if last slot exists).
    """
    if tf!="5m" or df is None or df.empty or not set(COLS)<=set(df.columns):
        return None
    idx=pd.DatetimeIndex(df.index)
    idx=idx.tz_localize(IST) if idx.tz is None else idx.tz_convert(IST)
    cutoff=pd.Timestamp.now(tz=IST) if now is None else pd.Timestamp(now)
    cutoff=cutoff.tz_localize(IST) if cutoff.tzinfo is None else cutoff.tz_convert(IST)
    mask=(idx+pd.Timedelta(minutes=5)<=cutoff)
    if not mask.any(): return None
    d=df.loc[mask,COLS]; ix=idx[mask]
    if not ix.is_monotonic_increasing or ix.has_duplicates:
        return None
    end=ix[-1]+pd.Timedelta(minutes=5)
    if end.normalize()!=cutoff.normalize() or cutoff-end>=pd.Timedelta(minutes=5) or end.weekday()>=5:
        return None
    day=ix[-1].normalize()
    today=ix.normalize()==day
    ixday=ix[today]
    expected=pd.date_range(day+pd.Timedelta(hours=9,minutes=15),ixday[-1],freq="5min")
    if not len(expected) or not ixday.equals(expected) or end>day+pd.Timedelta(hours=15,minutes=30):
        return None
    a=d.loc[today].apply(pd.to_numeric,errors="coerce").to_numpy(float)
    if (len(a)<1 or not np.isfinite(a).all() or (a[:,4]<=0).any()
        or (a[:,:4]<=0).any() or (a[:,1]<a[:,[0,2,3]].max(axis=1)).any()
        or (a[:,2]>a[:,[0,1,3]].min(axis=1)).any()):
        return None
    if prior_close is None:
        if today.all() or ix[~today][-1].strftime("%H:%M")!="15:25":
            return None
        prior_close=float(d.loc[~today,"Close"].iloc[-1])
    if not np.isfinite(prior_close) or prior_close<=0:
        return None
    i=len(a)-1
    def slot_rvol(j):
        slot=(ix.hour*60+ix.minute)==(ixday[j].hour*60+ixday[j].minute)
        past=pd.to_numeric(d.loc[slot & ~today,"Volume"],errors="coerce").tail(20)
        past=past[np.isfinite(past)&(past>0)]
        return a[j,4]/past.mean() if len(past)>=5 else np.nan
    def candidate(j):
        return _opening_candidate(a,j,prior_close,slot_rvol(j)) if j<=6 else _candidate(a,j,prior_close)
    x=candidate(i)
    if not x: return None
    # Stop repeated same-direction fresh promotions for 15 min. Existing later logic unchanged.
    if x["AccelerationPriority"]>=2:
        for j in range(max(0,i-3),i):
            old=candidate(j)
            if old and old["AccelerationPriority"]>=2 and old["Direction"]==x["Direction"]:
                return None
    x["AccelerationSlotRVOL"]=round(slot_rvol(i),2)
    x["AccelerationSignalIST"]=end.strftime("%Y-%m-%d %H:%M IST")
    x["Timestamp_dt"]=d.index[-1]
    x["Close"]=round(a[i,3],2)
    return x

def merge_live(base, signal):
    """Preserve legacy plan when direction agrees. Watch-only rows have no trade plan."""
    if signal is None:
        return base
    side=signal["Direction"]
    watch=bool(signal["WatchOnly"])
    if base is not None and base.get("Direction")==side:
        row=dict(base)
        row.update({k:v for k,v in signal.items() if k not in ("Close","Timestamp_dt","Direction")})
        if watch:
            row["WatchOnly"]=0
            row["AccelerationMode"]="PRE-SPIKE WATCH + legacy setup"
        return row
    if watch and base is not None:
        return base
    x=dict(signal)
    price=x["Close"]; invalid=x["AccelerationInvalidation"]
    risk=abs(price-invalid)
    stop=invalid if not watch and risk>0 else np.nan
    sign=1 if side=="LONG" else -1
    x.update(Pattern=x["AccelerationMode"], Setup=x["AccelerationMode"],
              TechnicalScore=x["AccelerationScore"], Grade="WATCH" if watch else "PILOT",
              TechnicalEvidence="Completed 5m; local RVOL; OHLCV traded-value and VWAP proxies",
              Close=price, StopLoss=stop,
              Target1R=round(price+sign*risk,2) if not watch and risk>0 else np.nan,
              Target2R=round(price+sign*risk*2,2) if not watch and risk>0 else np.nan,
              RiskPct=round(risk/price*100,2) if not watch and risk>0 else np.nan,
              RewardRisk=1.0 if not watch and risk>0 else np.nan,
              PremiumTier=0, MomentumSpike=0, EntryPattern=x["AccelerationMode"],
              ConsolidationHigh=np.nan, ConsolidationLow=np.nan, ConsolRangePct=np.nan,
              StructPos="AccelerationWatch" if watch else "AccelerationBreakout",
              RelativeVolume20=x["AccelerationSlotRVOL"])
    return x
