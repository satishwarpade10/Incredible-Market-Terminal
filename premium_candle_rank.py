"""Bounded, shared NFO 2%-OTM reference-candle research.
Uses actual broker historical OHLCV for a fixed option token, not sampled cash
prices as premium. No orders, subscription expansion, guessed fills or predictions.
Cash first-trade anchor must be observed at the opening of the selected candle.
"""
from __future__ import annotations
import logging
import threading
import time
import numpy as np
import pandas as pd
import nse_calendar as nse
from forward_momentum import observe

LOG=logging.getLogger("imt.premium_candles")
MINUTES={"5m":5,"10m":10,"15m":15,"30m":30,"1h":60}
COLS=["Open","High","Low","Close","Volume"]
MAX_PER_TF=6
MAX_PER_5M=8
MAX_AGE=150 # collect only within 150 seconds after the completed base candle
DISTANCE=.02
TOLERANCE=.01

def reference_contract(contracts,anchor,kind):
    """Nearest listed OTM strike to +/-2%; reject if outside 1–3%."""
    if not np.isfinite(anchor) or anchor<=0 or kind not in ("CE","PE"):return None
    direction=1 if kind=="CE" else -1
    eligible=[c for c in contracts if c.kind==kind and
              abs(direction*(c.strike/anchor-1)-DISTANCE)<=TOLERANCE+1e-9]
    if not eligible:return None
    return min(eligible,key=lambda c:(abs(direction*(c.strike/anchor-1)-DISTANCE),c.strike,c.token))

def bucket_start(end,tf):
    window=nse.session(end.date())
    if window is None:return None
    start,close=window
    if not start<end<=close:return None
    width=pd.Timedelta(minutes=MINUTES[tf])
    return start+((end-start-pd.Timedelta(nanoseconds=1))//width)*width

def aggregate(frame,tf,target):
    """Aggregate NFO 5m bars using the exact NSE grid, never pad missing trades."""
    if frame is None or frame.empty or not set(COLS)<=set(frame):return None
    if not isinstance(frame.index,pd.DatetimeIndex) or frame.index.has_duplicates:return None
    d=frame.loc[:,COLS].apply(pd.to_numeric,errors="coerce").copy().sort_index()
    d.index=d.index.tz_localize(nse.IST) if d.index.tz is None else d.index.tz_convert(nse.IST)
    start,close=nse.bounds(d.index)
    ends=nse.candle_ends(d.index,"5m",{"5m":5})
    a=d.to_numpy(float);o,h,l,c,v=a.T
    valid=(ends.notna() & (ends<=target) & np.isfinite(a).all(axis=1) &
           (l>0)&(v>0)&(h>=np.maximum(o,c))&(l<=np.minimum(o,c)))
    d=d.loc[valid];start=start[valid];close=close[valid]
    if d.empty:return None
    if tf=="5m":return d
    width=pd.Timedelta(minutes=MINUTES[tf])
    bidx=start+((d.index-start)//width)*width
    out=d.groupby(bidx,sort=True).agg({"Open":"first","High":"max","Low":"min","Close":"last","Volume":"sum"})
    counts=pd.Series(1,index=bidx).groupby(level=0).sum().reindex(out.index)
    _,session_end=nse.bounds(out.index);nominal=out.index+width
    end=nominal.where(nominal<=session_end,session_end)
    required=np.ceil((end-out.index)/pd.Timedelta(minutes=5))
    # Grid-valid unique base bars plus full count proves no internal gap.
    return out.loc[(counts.to_numpy()==required)&(end<=target)]

def observation(frame,contract,anchor,tf,target):
    """Rank the actual premium candle; a weak candle is factual, not qualified."""
    d=aggregate(frame,tf,target)
    start=bucket_start(target,tf)
    if d is None or d.empty or start is None or d.index[-1]!=start:return None
    r=d.iloc[-1];o,h,l,c,v=map(float,r);move=(c/o-1)*100
    span=h-l
    body=(c-o)/span if span>0 else 0
    edge=(c-l)/span if span>0 else 0
    past=d.iloc[:-1];prior=past.tail(20)
    baseline=float(np.median((prior.High-prior.Low)/prior.Open*100)) if len(prior)>=12 else None
    # Exact same-slot RVOL needs at least 3 earlier sessions. Missing stays unknown.
    same=past.loc[(past.index.hour==start.hour)&(past.index.minute==start.minute)&(past.index.normalize()<start.normalize())].tail(10)
    rvol=float(v/same.Volume.median()) if len(same)>=3 and same.Volume.median()>0 else None
    breakout=bool(len(past)>=3 and c>past.High.tail(3).max())
    expansion=((h-l)/o*100)/baseline if baseline and baseline>0 else None
    clip=lambda x:float(np.clip(x,0,1))
    # Score structure/range/volume within the premium's own volatility regime.
    # Same 55/45 blend principle as cash ForwardMomentum; not cash % thresholds.
    structural=30*clip(body)+20*clip(edge)+15*clip(move/max(baseline or 1,1e-6))
    if expansion is not None:structural+=15*clip((expansion-.7)/1.3)
    structural+=10*clip((rvol-.7)/1.3) if rvol is not None else 0
    structural+=10 if breakout else 0
    fwd=observe(d,tf,1)
    forward=fwd.get("ForwardEvidenceScore") if fwd else None
    score=.55*structural+.45*forward if forward is not None else structural
    solid=bool(move>0 and body>=.65 and edge>=.75)
    # Preserve time-window constraints for intraday follow-through.
    window=nse.session(target.date())
    needed=pd.Timedelta(minutes=20 if tf in ("5m","10m") else (30 if tf in ("15m","30m") else 60))
    horizon_ok=bool(window and target+needed<=window[1])
    return {"Stock":contract.ticker.removesuffix(".NS"),"Option":contract.symbol,"Expiry":str(contract.expiry),
            "Strike (₹)":contract.strike,"Reference cash (₹)":round(anchor,2),
            "OTM distance (%)":round(abs(contract.strike/anchor-1)*100,2),
            "Open (₹)":o,"High (₹)":h,"Low (₹)":l,"Close (₹)":c,"Premium move (%)":round(move,3),
            "Volume":int(v),"Candle close (IST)":target.strftime("%d-%b-%Y %H:%M IST"),
            "_score":round(score,2),"_solid":solid,"_horizon":horizon_ok,
            "_token":contract.token,"_ticker":contract.ticker,"_tf":tf,
            "_expiry":str(contract.expiry),"_body":body,"_rvol":rvol}

STOCK_COLUMNS=["Rank","Stock","Direction","Timeframe","Observation"]

def rank_view(rows):
    """Show one stock only, never the underlying NFO strike or model score."""
    if not rows:return pd.DataFrame(columns=STOCK_COLUMNS)
    ordered=sorted(rows,key=lambda r:(not (r["_solid"] and r["_horizon"]),-r["_score"],
                                       -r["Premium move (%)"],r["Option"]))
    output=[];seen=set()
    for r in ordered:
        if r["Stock"] in seen:continue
        seen.add(r["Stock"])
        output.append({"Rank":len(output)+1,"Stock":r["Stock"],
                       "Direction":"LONG" if r["Option"].endswith("CE") else "SHORT",
                       "Timeframe":r["_tf"],
                       "Observation":"Momentum" if r["_solid"] and r["_horizon"] else "Review only"})
    return pd.DataFrame(output,columns=STOCK_COLUMNS)

class PremiumCandleWorker:
    """One global shared worker; at most 8 NFO calls per 5m, never per viewer."""
    def __init__(self):
        self.lock=threading.RLock();self.thread=None;self.anchors={};self.views={};self.want={}
        self.attempted=set();self.base=None;self.calls=0;self.last_error=""
    def request(self,tf):
        if tf in MINUTES:
            with self.lock:self.want[tf]=time.monotonic()
    def _anchors(self,monitor,now):
        # Use only a verified sampled underlying opening trade, not a later LTP.
        current=nse.session(now.date())
        if current is None:return
        start,close=current
        if not start<=now<close:return
        now_s=now.timestamp()
        stamps=set()
        for tf,mins in MINUTES.items():
            width=pd.Timedelta(minutes=mins)
            opening=start+((now-start)//width)*width
            stamps.add(int(opening.timestamp()))
            prior=opening-width
            if prior>=start:stamps.add(int(prior.timestamp()))
        with monitor.lock:
            new={}
            for ticker,state in monitor.states.items():
                if ticker not in monitor.allowed:continue
                for b in state.bars:
                    if b.start in stamps and b.covered and 0<=b.first-b.start<=10 and b.first<=now_s and b.o>0:
                        new[(b.start,ticker)]=float(b.o)
        with self.lock:
            self.anchors.update({k:v for k,v in new.items() if k not in self.anchors})
            self.anchors={k:v for k,v in self.anchors.items() if 0<=now_s-k[0]<=7200}
    def _candidates(self,pilot,monitor,tf,target,now):
        start=bucket_start(target,tf)
        if start is None:return []
        seeds,events=monitor.option_inputs(now.timestamp())
        with pilot.lock:catalog=dict(pilot.catalog) if pilot.day==now.date() else {}
        with self.lock:anchors=dict(self.anchors)
        # Highest-priority early cash events, then the most active warmed cash
        # symbols. Reference contracts are not the execution contracts of PILOT.
        direction=[]
        for e in events:
            if e.get("stage")=="Fresh":
                direction.append((e["ticker"],"CE" if e["side"]==1 else "PE"))
        for ticker,_ in seeds:
            direction.extend(((ticker,"CE"),(ticker,"PE")))
        out=[];seen=set()
        for ticker,kind in dict.fromkeys(direction):
            anchor=anchors.get((int(start.timestamp()),ticker))
            if anchor is None:continue
            c=reference_contract(catalog.get(ticker,()),anchor,kind)
            if c is None or c.token in seen:continue
            seen.add(c.token);out.append((c,anchor))
            if len(out)>=MAX_PER_TF:break
        return out
    def step(self,pilot,monitor,fetch,scan_lock,now=None):
        now=nse.as_ist(now)
        if not nse.is_market_open(now):return
        self._anchors(monitor,now)
        base=nse.expected_end("5m",now,MINUTES)
        if base is None or base.date()!=now.date() or (now-base).total_seconds()>MAX_AGE:return
        with self.lock:
            if self.base!=base:self.base=base;self.calls=0;self.attempted.clear()
            requests=sorted((k for k,v in self.want.items() if time.monotonic()-v<1200),
                            key=lambda k:-self.want[k])
        tfs=list(dict.fromkeys([*requests,"5m"]))
        for tf in tfs:
            target=nse.expected_end(tf,now,MINUTES)
            if target is None or target.date()!=now.date():continue
            # Prior boundaries can be prepared on first viewer request; no
            # stale relabeling. Budget counts attempted token queries.
            candidates=self._candidates(pilot,monitor,tf,target,now)
            with self.lock:
                old=self.views.get(tf)
                if old is None or old[0]!=target:self.views[tf]=(target,{})
                cached=self.views[tf][1]
            for c,anchor in candidates:
                key=(tf,target,c.token)
                with self.lock:
                    if self.calls>=MAX_PER_5M:return
                    if len(cached)>=MAX_PER_TF:break
                    if c.token in cached or key in self.attempted:continue
                # Do not queue behind or block a heavy stock scan. Retry when
                # free, sharing the existing Angel quota and cooldown.
                if not scan_lock.acquire(blocking=False):return
                try:
                    with self.lock:
                        self.calls+=1;self.attempted.add(key)
                    frame=fetch(c,target)
                except Exception:
                    LOG.exception("NFO reference history failed");frame=None
                finally:scan_lock.release()
                row=observation(frame,c,anchor,tf,target)
                if row is not None:
                    with self.lock:
                        old=self.views.get(tf)
                        if old and old[0]==target:old[1][c.token]=row
                # Stop once this request would run into next boundary in live loop.
                if self.thread and self.thread.is_alive() and nse.expected_end("5m",nse.as_ist(),MINUTES)!=base:return
    def snapshot(self,tf,tickers,now=None):
        now=nse.as_ist(now);target=nse.expected_end(tf,now,MINUTES)
        with self.lock:
            hit=self.views.get(tf)
            if not hit or hit[0]!=target:return target,rank_view([])
            # Never present another boundary's values under this candle.
            values=[dict(x) for x in hit[1].values() if x["_ticker"] in set(tickers)]
        return target,rank_view(values)
    def start(self,pilot,monitor,fetch,scan_lock,connected=lambda:True):
        if self.thread and self.thread.is_alive():return
        def run():
            while True:
                try:
                    if connected():self.step(pilot,monitor,fetch,scan_lock)
                except Exception:LOG.exception("Premium candle worker failed; cash scanner unaffected")
                time.sleep(5)
        self.thread=threading.Thread(target=run,daemon=True,name="imt-nfo-premium-candles");self.thread.start()

PREMIUM_CANDLES=PremiumCandleWorker()
