"""Completed-candle forward-horizon research ranking, not trade prediction.
Targets are experimental underlying price excursions, not option premium targets.
All analog labels are resolved by the current signal close. Next-open measurement,
stop-before-target on ambiguous OHLC, no intraday overnight or short-window padding.
No broker actions or new candidate eligibility.
"""
from __future__ import annotations
import numpy as np
import pandas as pd
import nse_calendar as nse

IST="Asia/Kolkata"
# min/max subsequent bars, minimum meaningful underlying % move.
# 4h is the next NSE bucket (may be shortened), not a promised full four hours.
HORIZONS={"5m":(4,6,.60),"10m":(2,3,.65),"15m":(2,2,.75),
          "30m":(1,1,.90),"1h":(1,1,1.20),"4h":(1,1,1.60),
          "1d":(1,1,2.0),"1w":(1,1,4.0),"1mo":(1,1,8.0)}
MINUTES={"5m":5,"10m":10,"15m":15,"30m":30,"1h":60,"4h":240}
MIN_ANALOGS=15
MAX_ANALOGS=40
COLS=["Open","High","Low","Close","Volume"]

def _clean(d):
    if d is None or d.empty or not set(COLS)<=set(d.columns):return None
    if not isinstance(d.index,pd.DatetimeIndex) or d.index.has_duplicates or not d.index.is_monotonic_increasing:return None
    x=d.loc[:,COLS].apply(pd.to_numeric,errors="coerce").copy()
    x.index=x.index.tz_localize(IST) if x.index.tz is None else x.index.tz_convert(IST)
    a=x.to_numpy(float)
    o,h,l,c,v=a.T
    if not (np.isfinite(a).all() and np.all((l>0)&(h>=np.maximum(o,c))&(l<=np.minimum(o,c))&(h>=l)&(v>0))):return None
    return x

def _bucket(t):
    # Compare broadly similar session periods; exact slot volume uses separate baseline.
    m=t.hour*60+t.minute
    return 0 if m<600 else (1 if m<720 else (2 if m<780 else 3))

def _available_future_bars(t,tf):
    if tf not in MINUTES or tf=="4h":return HORIZONS[tf][1]
    window=nse.session(t.date())
    if window is None:return 0
    start,end=window
    width=pd.Timedelta(minutes=MINUTES[tf])
    if not start<=t<end or (t-start)%width!=pd.Timedelta(0):return 0
    return max(0,min(HORIZONS[tf][1],(end-min(t+width,end))//width))

def _window(idx,i,tf):
    """Only completed subsequent bars; a missing/short window has no label."""
    lo,hi,_=HORIZONS[tf]
    n=len(idx);t=idx[i]
    available=_available_future_bars(t,tf)
    if available<lo:return None
    # Match the pre-known scheduled horizon. Never treat a truncated input
    # dataset as a completed shorter 30-minute window.
    count=available
    if i+count>=n:return None
    subsequent=idx[i+1:i+count+1]
    if tf in MINUTES and tf!="4h":
        step=MINUTES[tf]*60*1_000_000_000
        if not np.all(np.diff(idx.asi8[i:i+count+1])==step) or subsequent[-1].normalize()!=t.normalize():return None
    elif tf=="4h":
        nxt=subsequent[0]
        window=nse.session(t.date())
        if window is None:return None
        start,end=window
        if t==start and start+pd.Timedelta(hours=4)<end:
            expected=start+pd.Timedelta(hours=4)
        elif t==start or t==start+pd.Timedelta(hours=4)<end:
            following=nse.next_session(t.date())
            expected=following[0] if following else None
        else:expected=None
        if expected is None or nxt!=expected:return None
    elif tf=="1d":
        following=nse.next_session(t.date())
        if following is None or subsequent[0].normalize()!=following[0].normalize():return None
    elif tf=="1w":
        if subsequent[0].tz_localize(None).to_period("W-SUN")!=t.tz_localize(None).to_period("W-SUN")+1:return None
    elif tf=="1mo":
        if subsequent[0].tz_localize(None).to_period("M")!=t.tz_localize(None).to_period("M")+1:return None
    return i+1,i+count+1,lo

def _features(d,tf,side):
    o,h,l,c,v=(d[k] for k in COLS)
    width=h-l; rng=100*width/o
    typical=rng.shift(1).rolling(20,min_periods=12).median()
    # Exact clock slot for intraday: compare previous distinct dates only.
    if tf in MINUTES:
        slots=d.index.hour*60+d.index.minute
        base=v.groupby(slots).transform(lambda x:x.shift(1).rolling(20,min_periods=5).median())
    else:base=v.shift(1).rolling(20,min_periods=12).median()
    body=(side*(c-o)/width.where(width>0))
    edge=(c-l)/width.where(width>0) if side==1 else (h-c)/width.where(width>0)
    expansion=rng/typical.where(typical>0)
    rvol=v/base.where(base>0)
    # Prior three-bar impulse excluding the signal. No overnight gap used.
    if tf in MINUTES:
        prev_o=o.groupby(d.index.normalize()).shift(3)
        prev_c=c.groupby(d.index.normalize()).shift(1)
    else:prev_o=o.shift(3);prev_c=c.shift(1)
    impulse=(side*(prev_c/prev_o-1)*100)/typical.where(typical>0)
    # Local historical overhead/underfoot levels already printed before signal.
    # Absence of a known level is explicitly unknown, not unlimited upside.
    levels=(h if side==1 else l).to_numpy(float)
    cp=c.to_numpy(float);room=np.full(len(d),np.nan)
    for i in range(1,min(20,len(d))):
        prior=side*(levels[:i]-cp[i])
        above=prior[prior>0]
        if len(above):room[i]=above.min()/cp[i]*100
    if len(d)>20:
        past=np.lib.stride_tricks.sliding_window_view(levels[:-1],20)
        dist=side*(past-cp[20:,None])
        nearest=np.where(dist>0,dist,np.inf).min(axis=1)
        room[20:]=np.where(np.isfinite(nearest),nearest/cp[20:]*100,np.nan)
    low,high,floor=HORIZONS[tf]
    target=np.maximum(floor,typical.to_numpy(float)*np.sqrt(high))
    # Fixed research adverse threshold; not the live strategy's actual stop.
    adverse=np.maximum(target*.50,typical.to_numpy(float)*.75)
    return pd.DataFrame({"body":body,"edge":edge,"expansion":expansion,"rvol":rvol,
        "impulse":impulse,"room_pct":room,"target_pct":target,"adverse_pct":adverse},index=d.index)

def _outcome(d,i,tf,side,target,adverse,*,values=None,window=None):
    window=_window(d.index,i,tf) if window is None else window
    if window is None or not np.isfinite(target) or not np.isfinite(adverse) or target<=0 or adverse<=0:return None
    begin,end,lo=window
    f=(d[COLS].to_numpy(float) if values is None else values)[begin:end]
    entry=float(f[0,0])
    if entry<=0:return None
    fav=(f[:,1]/entry-1)*100 if side==1 else (1-f[:,2]/entry)*100
    adv=(1-f[:,2]/entry)*100 if side==1 else (f[:,1]/entry-1)*100
    # Stop wins same-bar ties; mark stop gaps rather than assume obtainable target.
    hit=False;reason="No target"
    for k,(a,b) in enumerate(zip(adv,fav)):
        if a>=adverse:
            reason="Adverse first";break
        if b>=target:
            hit=True;reason="Target first";break
    min_close=side*(float(f[lo-1,3])/entry-1)*100
    end_close=side*(float(f[-1,3])/entry-1)*100
    # A transient wick alone does not qualify: directional close at min horizon.
    success=bool(hit and min_close>=.25*target and end_close>0)
    return {"target_first":bool(hit),"follow_through":success,"reason":reason,
            "mfe_pct":float(fav.max()),"mae_pct":float(adv.max()),"minimum_close_pct":min_close,
            "horizon_close_pct":end_close,"entry":entry,"bars":len(f)}

def _current_score(f):
    # Fixed structural score. No factor gain for missing volume/room.
    body,edge,exp=float(f.body),float(f.edge),float(f.expansion)
    if not np.isfinite([body,edge,exp,f.target_pct,f.adverse_pct]).all():return None
    clip=lambda x:float(np.clip(x,0,1))
    score=25*clip(body)+20*clip(edge)
    # Expanded but not excessively extended signal candle.
    score+=20*clip(1-abs(exp-1.45)/2.25)
    if np.isfinite(f.rvol):score+=15*clip((f.rvol-.7)/1.4)
    if np.isfinite(f.impulse):score+=10*clip(1-max(0,f.impulse)/3)
    if np.isfinite(f.room_pct):score+=10*clip(f.room_pct/f.target_pct)
    else:score+=5 # neutral unknown level, not maximum reward
    return float(np.clip(score,0,100))

def observe(frame,tf,side):
    """Return a current-candle prospective score with matured historical analogs.
    At most 40 non-overlapping comparable windows; 15 minimum. Empirical
    frequency is descriptive, not a calibrated future probability.
    """
    if tf not in HORIZONS or side not in (1,-1):return None
    d=_clean(frame)
    if d is None or len(d)<21:return None
    # Bound CPU/memory, keeping all available history for slower timeframes.
    d=d.tail(2200)
    if tf in MINUTES:
        t=d.index[-1];window=nse.session(t.date())
        if window is None:return None
        start,end=window
        if not start<=t<end or (t-start).total_seconds()%(60*MINUTES[tf]):
            return None
        session=d.index[d.index.normalize()==t.normalize()]
        if not session.equals(pd.date_range(session[0],t,freq=f"{MINUTES[tf]}min")):
            return None
    f=_features(d,tf,side);cur=f.iloc[-1];i=len(d)-1
    lo,hi,_=HORIZONS[tf];available=_available_future_bars(d.index[-1],tf)
    basic=_current_score(cur)
    if basic is None:return None
    out={"ForwardHorizonMinBars":lo,"ForwardHorizonMaxBars":hi,
         "ForwardTargetMovePct":round(float(cur.target_pct),3),"ForwardAdversePct":round(float(cur.adverse_pct),3),
         "ForwardRoomPct":round(float(cur.room_pct),3) if np.isfinite(cur.room_pct) else None,
         "ForwardStructureScore":round(basic,2),"ForwardAnalogCount":0,"ForwardAnalogFollowPct":None,
         "ForwardAnalogTargetFirstPct":None,"ForwardAnalogMedianMFE":None,"ForwardAnalogMedianMAE":None,
         "ForwardHorizonStatus":"Insufficient comparable history","ForwardEvidenceScore":round(basic,2)}
    if available<lo:
        out.update(ForwardHorizonStatus="Insufficient session time",ForwardEvidenceScore=None)
        return out
    if cur.body<.45 or cur.edge<.60:
        out.update(ForwardHorizonStatus="Weak directional candle",ForwardEvidenceScore=round(basic,2))
        return out
    # Similar candles only; same broad intraday session, same full/truncated
    # scheduled horizon, same direction, not future labels or other symbols.
    cols=["body","edge","expansion","rvol"]
    cv=cur[cols].to_numpy(float)
    if not np.isfinite(cv).all():return out
    mat=f[cols].to_numpy(float)
    dist=np.abs(mat-cv)/np.array([.35,.30,1.5,1.5])
    distance=np.mean(np.minimum(dist,5),axis=1)
    eligible=np.isfinite(distance)&(distance<=.85)&(mat[:,0]>=.45)&(mat[:,1]>=.60)
    eligible[i:]=False
    if tf in MINUTES:
        minute=d.index.hour.to_numpy()*60+d.index.minute.to_numpy()
        buckets=np.searchsorted([600,720,780],minute,side="right")
        eligible &= buckets==buckets[-1]
        if tf!="4h":
            width=pd.Timedelta(minutes=MINUTES[tf])
            starts,ends=nse.bounds(d.index)
            remain=(ends-d.index-width)/width
            horizons=np.clip(np.floor(remain),0,hi)
            eligible &= (horizons==available) & (d.index>=starts) & (d.index<ends)
    # Greedy nearest-neighbour selection with non-overlapping outcome windows.
    occupied=np.zeros(len(d),dtype=bool);labels=[];values=d[COLS].to_numpy(float)
    for j in sorted(np.flatnonzero(eligible),key=lambda k:(distance[k],-k)):
        window=_window(d.index,int(j),tf)
        if window is None:continue
        start,end,_=window
        if end>len(d) or occupied[j:end].any():continue
        rec=_outcome(d,int(j),tf,side,float(f.target_pct.iloc[j]),float(f.adverse_pct.iloc[j]),
                     values=values,window=window)
        if rec is None:continue
        occupied[j:end]=True;labels.append(rec)
        if len(labels)>=MAX_ANALOGS:break
    n=len(labels);out["ForwardAnalogCount"]=n
    if n>=MIN_ANALOGS:
        wins=sum(x["follow_through"] for x in labels)
        # Shrink small cohorts toward 50% for ranking; no future probability claim.
        shrunk=100*(wins+5)/(n+10)
        out.update(ForwardHorizonStatus="Historical analogs available",
            ForwardAnalogFollowPct=round(100*wins/n,2),
            ForwardAnalogTargetFirstPct=round(100*sum(x["target_first"] for x in labels)/n,2),
            ForwardAnalogMedianMFE=round(float(np.median([x["mfe_pct"] for x in labels])),3),
            ForwardAnalogMedianMAE=round(float(np.median([x["mae_pct"] for x in labels])),3),
            ForwardEvidenceScore=round(.55*basic+.45*shrunk,2))
    return out

def rank_forward(frame,tf):
    """Follow-through emphasis within first-candle priority lanes; watch/no session
    time rows remain visible but below usable-horizon confirmed candidates.
    Do not change trade eligibility, target, stop or public data permissions.
    """
    if frame is None or frame.empty or "ForwardEvidenceScore" not in frame:return frame
    d=frame.copy().reset_index(drop=True)
    if "Timeframe" in d and not d.Timeframe.astype(str).eq(tf).all():raise ValueError("Mixed timeframe")
    def num(col,default=0):
        return pd.to_numeric(d.get(col,pd.Series(default,index=d.index)),errors="coerce").replace([np.inf,-np.inf],np.nan)
    baseline=num("CombinedRankScore",np.nan).fillna(num("TechnicalScore",np.nan))
    evidence=num("ForwardEvidenceScore",np.nan)
    # Give prospective evidence substantial weight. Original first-candle
    # priority stays primary, legacy tiers break ties rather than hide better
    # follow-through candidates.
    d["ForwardRankScore"]=baseline.where(evidence.isna(),.55*baseline+.45*evidence).round(3)
    watch=num("WatchOnly").fillna(0).gt(0)
    status=d.get("ForwardHorizonStatus",pd.Series("",index=d.index))
    no_window=status.eq("Insufficient session time")
    # Even if history unavailable, retain original confirmed candidate ranking.
    d["_review_only"]=(watch|no_window).astype(int)
    d["_accel"]=num("AccelerationPriority").fillna(0)
    d["_tier"]=num("PremiumTier").fillna(0).where(d["_accel"].eq(0),0)
    d["_spike"]=num("MomentumSpike").fillna(0).where(d["_accel"].eq(0),0)
    d["_prior"]=np.arange(len(d))
    if evidence.notna().any():
        d=d.sort_values(["_review_only","_accel","ForwardRankScore","_tier","_spike","_prior"],
                        ascending=[True,False,False,False,False,True],na_position="last",kind="stable")
    else:
        d=d.sort_values(["_review_only","_prior"],ascending=[True,True],kind="stable")
    d=d.drop(columns=["_review_only","_accel","_tier","_spike","_prior"]).reset_index(drop=True)
    d["QualityRank"]=np.arange(1,len(d)+1)
    return d

def replay_completed_signals(frame,tf,signals):
    """Outcomes only, not a backtested execution strategy. Use signal's explicit
    direction/time; features recomputed only from its own completed prefix.
    Returns matured, non-overlapping signals using next bar open.
    """
    d=_clean(frame)
    if d is None or tf not in HORIZONS:return []
    lookup={t:i for i,t in enumerate(d.index)};rows=[];next_free=0
    mapped=[]
    for sig in signals:
        try:
            t=pd.Timestamp(sig["Timestamp_dt"])
            t=t.tz_localize(IST) if t.tzinfo is None else t.tz_convert(IST)
            if t in lookup and sig.get("Direction") in {"LONG","SHORT"}:mapped.append((lookup[t],sig))
        except (KeyError,ValueError,TypeError):continue
    for i,s in sorted(mapped,key=lambda p:p[0]):
        if i<next_free or s.get("WatchOnly")==1:continue
        side=1 if s["Direction"]=="LONG" else -1
        obs=observe(d.iloc[:i+1],tf,side)
        if obs is None:continue
        win=_window(d.index,i,tf)
        if win is None:continue
        outcome=_outcome(d,i,tf,side,obs["ForwardTargetMovePct"],obs["ForwardAdversePct"])
        if outcome is None:continue
        rows.append({"signal_open":str(d.index[i]),"side":s["Direction"],**obs,**outcome})
        next_free=win[1]
    return rows
