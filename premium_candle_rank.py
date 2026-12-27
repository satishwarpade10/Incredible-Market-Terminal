"""Strict underlying + NFO premium candle research.

A completed underlying candle must pass solid-body, activity and directional
price-action gates plus corroborating independent technical evidence.
Only then query one verified listed reference option: nearest 5% OTM on days
1–15, nearest 2% OTM on days 16–end, relative to the *previous trading
session's* completed daily close. Never substitute cash OHLC for NFO OHLCV.
No orders, institutional identity inference, or guarantee of returns.
"""
from __future__ import annotations
import logging
import json
import threading
import time
import numpy as np
import pandas as pd
import nse_calendar as nse

LOG=logging.getLogger("imt.premium_candles")
MINUTES={"5m":5,"10m":10,"15m":15,"30m":30,"1h":60,"4h":240}
SUPPORTED=(*MINUTES,"1d")
COLS=["Open","High","Low","Close","Volume"]
MAX_PER_5M=8 # shared with the existing conservative provider throttle
MAX_AGE=150 # intraday results must still be timely
LIVE_RETRY_SECONDS=45
REVIEW_RETRY_SECONDS=300
MAX_REVIEW_BACKOFF=3600
TOLERANCE=.01
STOCK_COLUMNS=["Rank","Stock","Direction","Timeframe"]

def distance_for(day):
    return .05 if day.day<=15 else .02

def reference_contract(contracts,anchor,kind,day):
    """Nearest available OTM, within 1 percentage point of the desired distance."""
    if not np.isfinite(anchor) or anchor<=0 or kind not in ("CE","PE"):return None
    distance=distance_for(day);side=1 if kind=="CE" else -1
    eligible=[c for c in contracts if c.kind==kind and c.expiry>day and
              abs(side*(c.strike/anchor-1)-distance)<=TOLERANCE+1e-9]
    if not eligible:return None
    return min(eligible,key=lambda c:(abs(side*(c.strike/anchor-1)-distance),c.strike,c.token))

def bucket_start(end,tf):
    window=nse.session(end.date())
    if window is None:return None
    start,close=window
    if not start<end<=close:return None
    if tf=="1d":return end.normalize()
    width=pd.Timedelta(minutes=MINUTES[tf])
    return start+((end-start-pd.Timedelta(nanoseconds=1))//width)*width

def _valid(frame,tf,target):
    if frame is None or frame.empty or not set(COLS)<=set(frame):return None
    if not isinstance(frame.index,pd.DatetimeIndex) or frame.index.has_duplicates:return None
    d=frame.loc[:,COLS].apply(pd.to_numeric,errors="coerce").copy().sort_index()
    d.index=d.index.tz_localize(nse.IST) if d.index.tz is None else d.index.tz_convert(nse.IST)
    if tf=="1d" and d.index.normalize().has_duplicates:return None
    ends=nse.candle_ends(d.index,tf,MINUTES)
    a=d.to_numpy(float);o,h,l,c,v=a.T
    good=(ends.notna() & (ends<=target) & np.isfinite(a).all(axis=1) & (l>0)&
          (v>0)&(h>=np.maximum(o,c))&(l<=np.minimum(o,c)))
    d=d.loc[good]
    return None if d.empty else d

def aggregate(frame,tf,target):
    """Actual NFO 5m constituent bars or actual broker daily bars; no padding."""
    source="1d" if tf=="1d" else "5m"
    d=_valid(frame,source,target)
    if d is None or tf in ("5m","1d"):return d
    start,_=nse.bounds(d.index)
    width=pd.Timedelta(minutes=MINUTES[tf])
    bidx=start+((d.index-start)//width)*width
    out=d.groupby(bidx,sort=True).agg({"Open":"first","High":"max","Low":"min","Close":"last","Volume":"sum"})
    counts=pd.Series(1,index=bidx).groupby(level=0).sum().reindex(out.index)
    _,session_end=nse.bounds(out.index);nominal=out.index+width
    end=nominal.where(nominal<=session_end,session_end)
    required=np.ceil((end-out.index)/pd.Timedelta(minutes=5))
    return out.loc[(counts.to_numpy()==required)&(end<=target)]

def _exact(d,tf,target):
    return d is not None and not d.empty and nse.candle_ends(d.index[-1:],tf,MINUTES)[0]==target

def _slot_history(d,tf):
    past=d.iloc[:-1];t=d.index[-1]
    if tf=="1d":return past.tail(20)
    return past.loc[(past.index.hour==t.hour)&(past.index.minute==t.minute)&
                    (past.index.normalize()<t.normalize())].tail(20)

def cash_observation(frame,tf,target,sector=None):
    """Strong cash candidates only; premium confirmation remains mandatory.

    A solid, directional candle and relative activity are hard prerequisites.
    Use corroborating evidence rather than requiring every lagging indicator to
    align before a first impulse. An absent sector is not positive evidence.
    Thresholds are experimental, not evidence of institutional identities.
    Reasons are server-only diagnostics.
    """
    d=_valid(frame,tf,target)
    if not _exact(d,tf,target):return None
    o,h,l,c,v=map(float,d.iloc[-1]);span=h-l
    out={"Close":c,"PreviousClose":None,"PreviousSession":None,"CashOK":False,
         "Direction":None,"CashScore":None,"TechnicalData":False,"CashReason":"history"}
    if tf=="1d":
        prior=nse.previous_close(target.date())
        if len(d)>1 and nse.candle_ends(d.index[-2:-1],"1d",MINUTES)[0]==prior:
            out.update(PreviousClose=float(d.Close.iloc[-2]),PreviousSession=str(prior.date()))
    if len(d)<(34 if tf=="4h" else 50):return out
    slot=_slot_history(d,tf)
    if len(slot)<(20 if tf=="1d" else 5):return out
    out["TechnicalData"]=True
    def reject(reason):
        out["CashReason"]=reason
        return out
    if span<=0 or c==o:return reject("body")
    side=1 if c>o else -1
    body=abs(c-o)/span;edge=(c-l)/span if side==1 else (h-c)/span
    if body<.65 or edge<.78:return reject("body")
    cl=d.Close;high=d.High;low=d.Low;previous=cl.shift()
    smooth=lambda x,n:x.ewm(alpha=1/n,adjust=False,min_periods=n).mean()
    atr=smooth(pd.concat([high-low,(high-previous).abs(),(low-previous).abs()],axis=1).max(axis=1),14)
    base=float(atr.iloc[-2])
    if not np.isfinite(base) or base<=0 or not .90<=span/base<=3.5:return reject("range")
    rvol=v/float(slot.Volume.median())
    tv=((h+l+c)/3)*v
    bv=float((((slot.High+slot.Low+slot.Close)/3)*slot.Volume).median())
    relative_value=tv/bv if bv>0 else 0
    # Representative notional, not exchange turnover. Below-normal activity
    # and low cash liquidity never qualify, even if other indicators agree.
    if rvol<1.15 or relative_value<1.15 or tv<(1e7 if tf=="1d" else 1e6*MINUTES[tf]):
        return reject("activity")
    previous_level=float(high.iloc[-2] if side==1 else low.iloc[-2])
    if side*(c-previous_level)<=0:return reject("price_action")
    past=d.iloc[:-1]
    level=float(past.High.tail(3).max() if side==1 else past.Low.tail(3).min())
    breakout=side*(c-level)>0
    if tf!="1d":
        start,_=nse.session(target.date())
        today=d.loc[d.index.normalize()==start.normalize()]
        if today.empty or not today.index.equals(pd.date_range(start,today.index[-1],freq=f"{MINUTES[tf]}min")):
            out["TechnicalData"]=False
            return reject("session_history")
        vw=float((((today.High+today.Low+today.Close)/3)*today.Volume).sum()/today.Volume.sum())
        if side*(c-vw)<=0:return reject("vwap")
    gain=cl.diff().clip(lower=0);loss=(-cl.diff()).clip(lower=0)
    av_up=smooth(gain,14);av_dn=smooth(loss,14)
    rs=float((100-100/(1+av_up/av_dn)).iloc[-1])
    # Preserve anti-chase protection at the extremes. RSI can accelerate from
    # neutral; a lagged trend need not already be mature.
    if not np.isfinite(rs) or not 22<=rs<=78:return reject("rsi_extreme")
    rsi_ok=52<=rs<=78 if side==1 else 22<=rs<=48
    fast=cl.ewm(span=20,adjust=False).mean()
    slow=cl.ewm(span=34 if tf=="4h" else 50,adjust=False).mean()
    ema_ok=side*(c-fast.iloc[-1])>0 and side*(fast.iloc[-1]-fast.iloc[-3])>0
    trend_ok=ema_ok and side*(fast.iloc[-1]-slow.iloc[-1])>0
    macd=cl.ewm(span=12,adjust=False).mean()-cl.ewm(span=26,adjust=False).mean()
    hist=macd-macd.ewm(span=9,adjust=False).mean()
    macd_ok=side*hist.iloc[-1]>0 and side*(hist.iloc[-1]-hist.iloc[-2])>=0
    up=high.diff();down=-low.diff()
    plus=100*smooth(up.where((up>down)&(up>0),0),14)/atr
    minus=100*smooth(down.where((down>up)&(down>0),0),14)/atr
    adx=smooth(100*(plus-minus).abs()/(plus+minus).replace(0,np.nan),14)
    ax=float(adx.iloc[-1])
    dmi_ok=np.isfinite(ax) and ax>=18 and side*(plus.iloc[-1]-minus.iloc[-1])>0
    if not (rsi_ok or macd_ok):return reject("directional_momentum")
    rel=aligned=0.;sector_known=False
    try:
        sbar,peerbar,br=(float(sector[k]) for k in ("stock_bar","sec_bar","br_bar"))
        sector_known=int(sector["peers"])>=3 and all(np.isfinite(x) for x in (sbar,peerbar,br)) and 0<=br<=1
        if sector_known:
            rel=side*(sbar-peerbar);aligned=br if side==1 else 1-br
    except (KeyError,TypeError,ValueError,OverflowError):pass
    sector_ok=sector_known and rel>0 and aligned>=.5
    # Strong individual leaders can emerge before sector alignment. Require
    # three of four confirmations when peers support; otherwise all four.
    # A smaller one-bar break needs all four and a supportive sector.
    votes=sum(map(bool,(rsi_ok,ema_ok,macd_ok,dmi_ok)))
    if sector_known and rel<=0:return reject("relative_strength")
    if breakout:
        if votes<(3 if sector_ok else 4):return reject("confirmation")
    elif votes<4 or not sector_ok:
        return reject("confirmation")
    clip=lambda x:float(np.clip(x,0,1))
    score=(22*body+13*edge+15*clip(rvol/2)+10*clip(span/base/2)+8*clip(ax/40 if np.isfinite(ax) else 0)
          +14*votes/4+5*bool(trend_ok)+5*bool(breakout)+5*clip(rel/.5)+3*aligned)
    out.update(CashOK=True,Direction="LONG" if side==1 else "SHORT",CashScore=round(score,2),CashReason="qualified")
    return out

def observation(frame,contract,anchor,tf,target):
    """Strict positive premium impulse on the exact completed option candle."""
    d=aggregate(frame,tf,target)
    if not _exact(d,tf,target):return None
    o,h,l,c,v=map(float,d.iloc[-1]);span=h-l
    if span<=0 or c<=o or (c-o)/span<.70 or (c-l)/span<.80:return None
    past=d.iloc[:-1];slot=_slot_history(d,tf)
    if len(past)<8 or len(slot)<(8 if tf=="1d" else 3):return None
    baseline=float(((past.High-past.Low)/past.Open).tail(12).median())
    if not np.isfinite(baseline) or baseline<=0:return None
    expansion=(span/o)/baseline
    rvol=v/float(slot.Volume.median())
    if not 1.15<=expansion<=5 or rvol<1.15 or c<=past.High.tail(3).max():return None
    # Positive premium volume is observed; spread/depth and OI are not inferred.
    clip=lambda x:float(np.clip(x,0,1))
    premium=35*(c-o)/span+20*(c-l)/span+20*clip(rvol/2.5)+15*clip(expansion/2.5)+10*clip((c/o-1)/baseline)
    return {"Stock":contract.ticker.removesuffix(".NS"),"Direction":"LONG" if contract.kind=="CE" else "SHORT",
            "Timeframe":tf,"_ticker":contract.ticker,"_score":round(premium,2),
            "_token":contract.token,"_anchor":anchor,"_strike":contract.strike,
            "_distance":distance_for(target.date()),"_premium_move":(c/o-1)*100}

def rank_view(rows):
    ordered=sorted(rows,key=lambda r:(-r["_score"],-r["_premium_move"],r["Stock"]))
    output=[];seen=set()
    for r in ordered:
        if r["Stock"] in seen:continue
        seen.add(r["Stock"])
        output.append({"Rank":len(output)+1,"Stock":r["Stock"],"Direction":r["Direction"],"Timeframe":r["Timeframe"]})
    return pd.DataFrame(output,columns=STOCK_COLUMNS)

def prior_close(daily,ticker,target):
    """Exact preceding NSE session, from verified daily data (never LTP)."""
    if daily is None or daily.empty:return None
    prior=nse.previous_close(target.date()).date()
    rows=daily.loc[daily.Symbol==ticker]
    if len(rows)!=1:return None
    r=rows.iloc[0]
    try:
        if str(r.Session)==str(prior):value=float(r.Close)
        elif str(r.Session)==str(target.date()) and str(r.PreviousSession)==str(prior):value=float(r.PreviousClose)
        else:return None
        return value if np.isfinite(value) and value>0 else None
    except (ValueError,TypeError,AttributeError):return None

def _timely(tf,target,now):
    if tf=="1d":return now>=target+nse.PUBLICATION_DELAY
    # Outside market hours the latest completed session is review-only.
    # Do not carry it forward once the next trading session opens.
    if not nse.is_market_open(now):
        window=nse.session(target.date())
        return bool(window and target==window[1] and now>=target+nse.PUBLICATION_DELAY)
    window=nse.session(target.date())
    needed=pd.Timedelta(minutes=20 if tf in ("5m","10m") else (30 if tf in ("15m","30m") else 60))
    return bool(window and target.date()==now.date() and 0<=(now-target).total_seconds()<=MAX_AGE and now+needed<=window[1])

class PremiumCandleWorker:
    """Shared, rate-limited verification queue, ranked only after both gates pass."""
    def __init__(self):
        self.lock=threading.RLock();self.thread=None;self.views={};self.want={}
        self.base=None;self.calls=0;self.catalog={};self.catalog_day=None;self.last_load=0
        self.shadow_last=0;self.shadow_log=0
        self.shadow_flush=0;self.shadow_prune=None;self.shadow_base=None;self.shadow_cursor=0
        self.audit_latest={};self.audit_heartbeat=0.
    def request(self,tf):
        if tf in SUPPORTED:
            with self.lock:self.want[tf]=time.monotonic()
    def _catalog(self,pilot,loader,allowed,day,now):
        with pilot.lock:
            if pilot.day==day and pilot.catalog:return dict(pilot.catalog)
        if self.catalog_day==day and self.catalog:return self.catalog
        if self.last_load and time.monotonic()-self.last_load<600:return {}
        self.last_load=time.monotonic()
        try:
            catalog=loader(set(allowed),day)
            if catalog:self.catalog=catalog;self.catalog_day=day
        except Exception:LOG.exception("Strict premium instrument master unavailable")
        return self.catalog if self.catalog_day==day else {}
    def _shadow_step(self,pilot,loader,allowed,daily,now):
        # Explicit research switch. Never changes any customer rank or REST budget.
        from nfo_ws_candles import enabled, reference_plan, SHADOW
        if not enabled():return
        window=nse.session(now.date())
        if not window or not window[0]-pd.Timedelta(minutes=10)<=now<window[1]:return
        if time.monotonic()-self.shadow_last<15:return
        self.shadow_last=time.monotonic()
        # Warm the public contract catalog ahead of the socket's normal
        # 09:13 startup so the opening candle is not lost to master download.
        catalog=self._catalog(pilot,loader,allowed,now.date(),now)
        if not catalog or now<window[0]-pd.Timedelta(minutes=2):return
        import live_feed
        if not live_feed.momentum_connected():return
        live_feed.subscribe_option_shadow(reference_plan(daily,catalog,allowed,now),now.date())
        if time.monotonic()-self.shadow_log>=60:
            self.shadow_log=time.monotonic()
            LOG.warning("NFO WebSocket shadow coverage %s",SHADOW.status(now.timestamp()))

    def _shadow_capture(self,now):
        from nfo_ws_candles import enabled,SHADOW
        if not enabled():return
        from nfo_shadow_store import configured_store
        if time.monotonic()-self.shadow_flush<60:return
        self.shadow_flush=time.monotonic()
        store=configured_store()
        if store is None:return
        if self.shadow_prune!=now.date():
            store.prune(now);self.shadow_prune=now.date()
        snapshots=SHADOW.snapshots(now)
        if snapshots:store.observed(snapshots,now,now)
        stats=store.parity(now.date(),now)
        LOG.warning("NFO durable shadow comparison %s",stats)

    def _shadow_record(self,c,data,tf,target,now):
        from nfo_ws_candles import enabled,SHADOW
        if not enabled():return
        if tf!="1d":SHADOW.compare_history(c,data,target)
        from nfo_shadow_store import configured_store
        store=configured_store()
        if store is None:return
        # Store only true broker history. The cache is private research; even
        # when a completed candle is recovered, it cannot change customer rank.
        source="1d" if tf=="1d" else "5m"
        store.broker(c,source,data,target,now)
        recovered=store.history(c,source,target,now)
        agg=aggregate(recovered,tf,target)
        if _exact(agg,tf,target):
            LOG.info("NFO private history coverage %s %s same_slot=%s",
                     c.ticker,tf,len(_slot_history(agg,tf)))
    
    def _shadow_sample(self,fetch,scan_lock,now):
        """One explicit-scope comparison per 5m slot, only after ranking work.
        No extra quota pool, no unscheduled calls when disabled/unscoped.
        """
        from nfo_ws_candles import enabled,SHADOW
        import os
        if not enabled() or not os.environ.get("IMT_NFO_WS_SHADOW_SYMBOLS","").strip():return
        if self.calls>=MAX_PER_5M or not nse.is_market_open(now):return
        target=nse.expected_end("5m",now,MINUTES)
        if target is None or target.date()!=now.date() or not _timely("5m",target,now):return
        if target==self.shadow_base:return
        contracts=SHADOW.contracts()
        if not contracts:return
        if not scan_lock.acquire(blocking=False):return
        try:
            self.shadow_base=target;self.calls+=1
            c=contracts[self.shadow_cursor%len(contracts)]
            self.shadow_cursor+=1
            data=fetch(c,target,"5m")
        except Exception:
            LOG.exception("NFO bounded shadow sample unavailable");return
        finally:scan_lock.release()
        try:self._shadow_record(c,data,"5m",target,max(now,nse.as_ist()))
        except Exception:LOG.exception("NFO shadow sample record failed")

    def _audit(self,tf,target,now,view,phase):
        """Private production evidence, not a signal or a quote/order record.
        Emit on status/priority changes, not each polling loop; include only
        completed signals and their first detection timestamp, never credentials.
        """
        if tf == "1d" or not nse.is_market_open(now) or target.date()!=now.date():
            return
        with self.lock:
            qualified=view["qualified"]
            checked=view["checked"]
            ordered=sorted(view["rows"].values(),key=lambda r:(-r["_score"],-r["_premium_move"],r["Stock"]))
            rows=[dict(rank=i+1,stock=r["Stock"],direction=r["Direction"],
                       token=str(r["_token"]),strike=r["_strike"],expiry=r.get("_expiry"),kind=r.get("_kind"),first_seen=r.get("_first_seen"),
                       cash_close=r.get("_cash_close"),premium_close=r.get("_premium_close"))
                  for i,r in enumerate(ordered)]
            payload=dict(timeframe=tf,candle_end=str(target),phase=phase,
                         cash_covered=view["coverage"],technical_covered=view["technical_covered"],
                         cash_candidates=sorted(qualified),checked={k:checked[k] for k in sorted(qualified) if k in checked},
                         pending=view["pending"],anchor_missing=view["anchor_missing"],rows=rows)
            key=json.dumps({k:v for k,v in payload.items() if k!="phase"},sort_keys=True,default=str)
            if self.audit_latest.get(tf)==(key,phase) or (self.audit_latest.get(tf,(None,None))[0]==key and phase!="catalog_unavailable"):return
            self.audit_latest[tf]=(key,phase)
        payload["observed_at"]=str(now)
        LOG.warning("IMT_LIVE_RANK_AUDIT %s",json.dumps(payload,sort_keys=True,default=str))

    def step(self,pilot,loader,allowed,read_cash,fetch,scan_lock,now=None):
        now=nse.as_ist(now);base=now.floor("5min")
        if self.base!=base:self.base=base;self.calls=0
        with self.lock:
            requests=sorted((k for k,v in self.want.items() if time.monotonic()-v<1200),key=lambda k:-self.want[k])
        daily=read_cash("1d")
        # Feed-health evidence even when no eligible stock or completed candle.
        if self.thread and self.thread.is_alive() and nse.is_market_open(now) and time.monotonic()-self.audit_heartbeat>=60:
            self.audit_heartbeat=time.monotonic()
            try:
                import live_feed, angel_data
                from nfo_ws_candles import SHADOW, enabled
                connected=live_feed.momentum_connected()
                fresh,quotes,contracts=pilot.coverage(now.timestamp(),connected)
                LOG.warning("IMT_LIVE_FEED_AUDIT %s",json.dumps(dict(
                    observed_at=str(now),cash_socket=connected,pilot_fresh=fresh,
                    option_quotes=quotes,option_contracts=contracts,
                    historical_rest=angel_data.history_enabled(),shadow_enabled=enabled(),
                    shadow=SHADOW.status(now.timestamp())),default=str,sort_keys=True))
            except Exception:
                LOG.exception("Live feed audit unavailable")
        try:self._shadow_step(pilot,loader,allowed,daily,now)
        except Exception:LOG.exception("NFO WebSocket shadow unavailable; ranking unchanged")
        # Live first-candle priority; closed market: daily first, then requested review.
        order=["5m",*requests,"30m","1h","1d"] if nse.is_market_open(now) else ["1d",*requests]
        for tf in dict.fromkeys(order):
            target=nse.expected_end(tf,now,MINUTES)
            if target is None or not _timely(tf,target,now):continue
            cash=daily if tf=="1d" else read_cash(tf)
            if cash is None or str(cash.attrs.get("imt_scheduler_boundary"))!=str(target):continue
            candidates=[];anchor_missing=0;chase_rejected=0;direction_rejected=0
            for _,r in cash.iterrows():
                if r.get("CashOK") is not True and r.get("CashOK")!=True:continue
                anchor=prior_close(daily,r.Symbol,target)
                if anchor is None:
                    anchor_missing+=1;continue
                if abs(float(r.Close)/anchor-1)>.07:
                    chase_rejected+=1;continue
                # Require net stock movement in the same direction as its cash candle.
                if (1 if r.Direction=="LONG" else -1)*(float(r.Close)-anchor)<=0:
                    direction_rejected+=1;continue
                candidates.append((r.Symbol,r.Direction,float(r.CashScore),anchor))
            candidates.sort(key=lambda x:(-x[2],x[0]))
            with self.lock:
                old=self.views.get(tf)
                if old is None or old["target"]!=target:
                    old={"target":target,"rows":{},"checked":{},"pending":0,"qualified":set(),"coverage":0,"identity":{}}
                    self.views[tf]=old
                identity={t:(direction,anchor) for t,direction,score,anchor in candidates}
                for t in set(old["identity"])|set(identity):
                    if old["identity"].get(t)!=identity.get(t):
                        old["checked"].pop(t,None);old["rows"].pop(t,None);old.get("miss",{}).pop(t,None)
                old["identity"]=identity
                old["anchor_missing"]=anchor_missing
                old["qualified"]={x[0] for x in candidates}
                # Do not retain a result for an underlying row that lost verified eligibility.
                old["rows"]={k:v for k,v in old["rows"].items() if k in old["qualified"]}
                old["coverage"]=int(len(cash))
                old["technical_covered"]=int(cash.TechnicalData.eq(True).sum()) if "TechnicalData" in cash else 0
                old["reasons"]=dict(cash.attrs.get("imt_cash_reasons",{}))
                old["reasons"].update(anchor_missing=anchor_missing,chase_rejected=chase_rejected,direction_rejected=direction_rejected)
                old["pending"]=len(old["qualified"]-set(old["checked"]))
            self._audit(tf,target,now,old,"cash_ready")
            if not candidates:continue
            catalog=self._catalog(pilot,loader,allowed,target.date(),now)
            if not catalog:
                self._audit(tf,target,now,old,"catalog_unavailable")
                continue
            # New candidates precede retryable provider misses, preserving
            # the shared budget for securities that have not yet been checked.
            with self.lock:
                queue=sorted(candidates,key=lambda x: x[0] in old.get("miss",{}))
            live=tf!="1d" and nse.is_market_open(now)
            for ticker,direction,cs,anchor in queue:
                if self.calls>=MAX_PER_5M:return
                with self.lock:
                    miss=old.get("miss",{}).get(ticker)
                    checked=old["checked"].get(ticker)
                    if checked is not None and (checked!="unavailable" or miss is None):continue
                    if miss:
                        last,count=miss
                        if live:
                            # One retry within the fresh window. Never carry an
                            # intraday signal past its existing timeliness gate.
                            if count>=2:continue
                            wait=LIVE_RETRY_SECONDS
                        else:
                            wait=(REVIEW_RETRY_SECONDS if count==1 else
                                  min(MAX_REVIEW_BACKOFF,900*2**min(count-2,2)))
                        if (now-last).total_seconds()<wait:continue
                c=reference_contract(catalog.get(ticker,()),anchor,"CE" if direction=="LONG" else "PE",target.date())
                if c is None or c.expiry<now.date():
                    with self.lock:
                        old["checked"][ticker]="no_contract"
                        old.get("miss",{}).pop(ticker,None)
                        old["pending"]=len(old["qualified"]-set(old["checked"]))
                    self._audit(tf,target,now,old,"option_checked")
                    LOG.info("Reference option unavailable for %s on %s",ticker,target.date())
                    continue
                if not scan_lock.acquire(blocking=False):return
                try:
                    self.calls+=1
                    data=fetch(c,target,tf)
                except Exception:
                    LOG.exception("NFO reference lookup failed");data=None
                finally:scan_lock.release()
                # Isolated research persistence and exact constituent-bar comparison.
                try:self._shadow_record(c,data,tf,target,max(now,nse.as_ist()))
                except Exception:LOG.exception("NFO shadow comparison failed")
                # Optional licensed exchange-final DAILY history. Existing live
                # or cash sources are never overwritten; shadow stays rank-neutral.
                archive_retry=False
                if tf=="1d":
                    try:
                        from nse_fo_bhavcopy import resolve, configured, mode
                        if configured():
                            b=aggregate(data,tf,target)
                            broker_complete=(_exact(b,tf,target) and len(b)>=9 and len(_slot_history(b,tf))>=8)
                            data,archive_reason,archive_used=resolve(c,target,now,data,broker_complete)
                            archive_retry=(mode()=="rank" and not broker_complete and not archive_used)
                            if archive_used:LOG.warning("NFO verified exchange daily fallback %s %s",ticker,target)
                    except Exception:LOG.exception("NSE daily archive fallback unavailable")
                row=observation(data,c,anchor,tf,target)
                with self.lock:
                    # A valid but weak candle must not be called missing.
                    agg=aggregate(data,tf,target)
                    if not _exact(agg,tf,target):
                        # A provider timeout, cooldown or delayed bar is not a
                        # permanent rejection. Keep it unranked and retry with
                        # bounded backoff until the exact candle can be verified.
                        attempts=old.setdefault("miss",{});_,count=attempts.get(ticker,(None,0))
                        attempts[ticker]=(now,count+1)
                        if count+1>=2:old["checked"][ticker]="unavailable"
                    elif len(agg)<9 or len(_slot_history(agg,tf))<(8 if tf=="1d" else 3):
                        # With approved archive fallback, incomplete history may
                        # become available later; keep it unranked and retry.
                        old["checked"][ticker]="unavailable"
                        if archive_retry:
                            attempts=old.setdefault("miss",{});_,count=attempts.get(ticker,(None,0))
                            attempts[ticker]=(now,count+1)
                        else:
                            old.get("miss",{}).pop(ticker,None)
                    else:
                        old.get("miss",{}).pop(ticker,None)
                        old["checked"][ticker]="qualified" if row else "weak"
                        if row:
                            row["_score"]=round(.65*row["_score"]+.35*cs,2)
                            row["_first_seen"]=str(max(now,nse.as_ist())) if self.thread and self.thread.is_alive() else str(now)
                            row["_cash_close"]=float(cash.loc[cash.Symbol==ticker,"Close"].iloc[0])
                            row["_premium_close"]=float(agg.Close.iloc[-1])
                            row["_expiry"]=str(c.expiry);row["_kind"]=c.kind
                            old["rows"][ticker]=row
                    old["pending"]=len(old["qualified"]-set(old["checked"]))
                self._audit(tf,target,max(now,nse.as_ist()) if self.thread and self.thread.is_alive() else now,old,"option_checked")
                if self.thread and self.thread.is_alive() and tf!="1d" and not _timely(tf,target,nse.as_ist()):break
        try:self._shadow_sample(fetch,scan_lock,now)
        except Exception:LOG.exception("NFO shadow sample unavailable; ranking unchanged")
    def snapshot(self,tf,tickers,now=None):
        now=nse.as_ist(now);target=nse.expected_end(tf,now,MINUTES);allowed=set(tickers)
        with self.lock:
            v=self.views.get(tf)
            if not v or v["target"]!=target or (tf!="1d" and not _timely(tf,target,now)):
                return target,rank_view([]),None
            values=[dict(r) for k,r in v["rows"].items() if k in allowed]
            status={"cash_covered":v["coverage"],"technical_covered":v["technical_covered"],"cash_candidates":len(v["qualified"]),
                    "checked":len(v["qualified"]&set(v["checked"])),"unavailable":sum(1 for k,s in v["checked"].items() if k in v["qualified"] and s=="unavailable"),
                    "pending":len(v["qualified"]-set(v["checked"])),"no_contract":sum(1 for k,s in v["checked"].items() if k in v["qualified"] and s=="no_contract"),"anchor_missing":v["anchor_missing"],"cash_reasons":dict(v.get("reasons",{}))}
        return target,rank_view(values),status
    def start(self,pilot,loader,allowed,read_cash,fetch,scan_lock):
        if self.thread and self.thread.is_alive():return
        def run():
            while True:
                try:self.step(pilot,loader,allowed,read_cash,fetch,scan_lock)
                except Exception:LOG.exception("Strict premium worker failed; cash rankings unaffected")
                # Flush after all ranking work (including early budget returns).
                try:self._shadow_capture(nse.as_ist())
                except Exception:LOG.exception("NFO shadow persistence unavailable; ranking unchanged")
                time.sleep(5)
        self.thread=threading.Thread(target=run,daemon=True,name="imt-nfo-strict-candles");self.thread.start()

PREMIUM_CANDLES=PremiumCandleWorker()
