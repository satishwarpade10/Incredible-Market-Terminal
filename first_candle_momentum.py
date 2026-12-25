"""Live-only research detector. Sampled Angel SNAP_QUOTE trades, not official OHLCV.
No orders, REST history fetches, or retrospective notification times.
The first-candle clock is the qualifying completed 1m candle's start (conservative).
"""
from __future__ import annotations
from collections import deque
from dataclasses import dataclass, replace
from datetime import datetime, time, timedelta
from math import isfinite
from statistics import median
import logging
import threading
from zoneinfo import ZoneInfo
from momentum_window import WindowBook
from institutional_context import aligned_return, PeerContext, sustained_depth

IST = ZoneInfo('Asia/Kolkata')
BODY_MIN = .65
CLOSE_MIN = .80
FRESH_SECS = 300
STALE_SECS = 15
COOLDOWN_SECS = 1200
LOG = logging.getLogger('imt.first_candle')


def _at(ts):
    return datetime.fromtimestamp(ts, IST)


def _market(ts):
    d = _at(ts)
    return d.weekday() < 5 and time(9,15) <= d.time() < time(15,30)


def window(ts):
    t = _at(ts).time()
    if time(9,15) <= t < time(9,50): return 'OPENING'
    if time(11,0) <= t < time(13,0): return 'MIDDAY'
    if time(13,0) <= t < time(15,30): return 'AFTERNOON'
    return 'OTHER'


@dataclass
class Bar:
    start: int
    first: float
    last: float
    o: float
    h: float
    l: float
    c: float
    vol: int
    turnover: float
    n: int = 1
    # Complete minute coverage can be trusted from a continuous earlier minute or
    # a trade within the first 5 seconds of the session. After reconnect, wait.
    covered: bool = False

    def add(self, ts, p, dv):
        self.last = ts; self.h = max(self.h,p); self.l = min(self.l,p)
        self.c = p; self.vol += dv; self.turnover += dv*p; self.n += 1


def _solid(o,h,l,c,side):
    r = h-l
    if r <= 0: return False
    return (side*(c-o)>0 and abs(c-o)/r >= BODY_MIN and
            ((c-l)/r if side==1 else (h-c)/r)>=CLOSE_MIN)


def _combined(bars):
    return bars[0].o,max(b.h for b in bars),min(b.l for b in bars),bars[-1].c


class State:
    def __init__(self):
        self.bars = deque(maxlen=40)
        self.last_ts = None; self.cum = None; self.day = None
        self.vwap = None; self.prior = None; self.spread = None
        self.active = None; self.cooldown = {}; self.last_evaluated = None
        self.depth_samples = deque(maxlen=120)

    def ingest(self, ts, p, cum, vwap, prior, spread, depth=None):
        day = _at(ts).date()
        if self.day != day:
            self.__init__(); self.day=day
        if self.last_ts is not None and (ts < self.last_ts or cum < self.cum):
            # Out-of-order or cumulative reset, never create fictitious positive volume.
            return
        if self.cum is not None and cum == self.cum:
            return  # quote/depth-only updates are not trades
        prev = self.last_ts
        start = int(ts)//60*60
        day_open = _at(ts).replace(hour=9,minute=15,second=0,microsecond=0).timestamp()
        opening = prev is None and 0 <= ts-day_open <= 5
        delta = 0 if prev is None else cum-self.cum  # never attribute auction/initial cumulative quantity to the first observed tick
        # A mid-session initial sample/reconnect cannot attribute earlier volume.
        # A gap over 75 seconds invalidates continuity and cannot create a trigger.
        continuous = prev is not None and 0 <= ts-prev <= 75
        if not continuous and not opening:
            self.bars.clear(); self.depth_samples.clear(); self.active=None; delta=0
        if not self.bars or self.bars[-1].start != start:
            covered = opening or (continuous and int(prev)//60*60 == start-60 and ts-start<=10 and prev>=start-15)
            self.bars.append(Bar(start,ts,ts,p,p,p,p,delta,delta*p,covered=covered))
        else:
            self.bars[-1].add(ts,p,delta)
        self.last_ts=ts; self.cum=cum; self.vwap=vwap; self.prior=prior; self.spread=spread
        # Store only actual cumulative-volume advances; quote-only repeats cannot inflate evidence.
        if delta>0: self.depth_samples.append((ts,depth))

    def _qualify(self, now):
        if len(self.bars)<2 or self.last_ts is None or not 0<=now-self.last_ts<=STALE_SECS:
            return None
        bars=list(self.bars)
        # Accept only the last finished minute and a subsequent live trade; no look-ahead.
        completed=[b for b in bars if b.start+60<=now]
        if not completed: return None
        b=completed[-1]
        if not b.covered or b.n<3 or b.last<b.start+45 or self.last_ts<b.start+60 or now-b.start>=120 or b.vol<=0:
            return None
        if self.last_evaluated==b.start: return None
        self.last_evaluated=b.start
        if not self.vwap or not self.prior or abs(b.c/self.prior-1)*100>7: return None
        if self.spread is not None and self.spread>.15: return None
        prior_bars=[x for x in completed[:-1] if x.covered and x.n>=3 and x.vol>0 and x.last>=x.start+45]
        which=window(b.start)
        # Opening first minute uses open-to-close pressure and liquidity, no invented RVOL.
        opening_first = which=='OPENING' and _at(b.start).time()==time(9,15)
        n=min(8,len(prior_bars))
        if not opening_first and n< (1 if which=='OPENING' else 5): return None
        base=prior_bars[-n:] if n else []
        if base and any(y.start-x.start!=60 for x,y in zip(base,base[1:])): return None
        if base and base[-1].start!=b.start-60: return None
        local=b.vol/median(x.vol for x in base) if base else None
        # First 5-minute bucket must ALSO show a solid directional body, not just one strong minute.
        bucket=b.start//300*300
        group=[x for x in completed if bucket<=x.start<=b.start]
        if not group or group[0].start!=bucket or not all(x.covered for x in group): return None
        if any(y.start-x.start!=60 for x,y in zip(group,group[1:])): return None
        o,h,l,c=_combined(group)
        for side in (1,-1):
            if now < self.cooldown.get(side,0): continue
            if not _solid(b.o,b.h,b.l,b.c,side) or not _solid(o,h,l,c,side): continue
            if side*(b.c-self.vwap)<=0: continue
            move=side*(b.c/b.o-1)*100
            if move<.18 or move>2.5 or b.turnover<2_000_000: continue
            # A gradual turnover build can qualify before a 2.5x surge.
            # Use earlier disjoint completed minutes, not future/partial bars.
            pressure=(median(x.vol for x in base[-3:])/median(x.vol for x in base[:-3])) if len(base)>=6 else None
            gradual=pressure is not None and pressure>=1.4 and local>=1.15 and b.turnover>=4_000_000
            if base and ((local<1.35 and not gradual) or side*(b.c-(max(x.h for x in base[-5:]) if side==1 else min(x.l for x in base[-5:])))<=0): continue
            expansion=None; compression=None
            if base:
                atr=median(x.h-x.l for x in base)
                if atr<=0 or abs(b.c-b.o)<.7*atr: continue
                expansion=abs(b.c-b.o)/atr
                compression=(max(x.h for x in base[-5:])-min(x.l for x in base[-5:]))/atr
                # Reject chasing a preceding multi-minute impulse. Opening gap itself is not counted.
                if len(base)>=3 and side*(base[-1].c/base[-3].o-1)*100>.65: continue
            trigger=(max(x.h for x in base[-5:]) if side==1 else min(x.l for x in base[-5:])) if base else b.o
            score=50+15*abs(b.c-b.o)/(b.h-b.l)+10*abs(c-o)/(h-l)+min(move,1)*12+(min(local,3)*4 if local else 0)+(3 if which!='OTHER' else 0)
            return dict(side=side,start=b.start,detected=now,trigger=trigger,price=b.c,
                        score=round(min(score,99),1),body=round(abs(c-o)/(h-l)*100,1),
                        minute_body=round(abs(b.c-b.o)/(b.h-b.l)*100,1),local=round(local,2) if local is not None else None,
                        value=round(b.turnover/1e7,2),window=which,status='SOLID 1m / 5m DEVELOPING',
                        bucket=bucket,opening_first=opening_first,move=move,
                        bucket_move=side*(c/o-1)*100,expansion=expansion,compression=compression,pressure=pressure)
        return None

    def evaluate(self, now):
        if self.last_ts is None or not 0<=now-self.last_ts<=STALE_SECS:
            self.active=None; return None
        a=self.active
        if a is not None:
            side=a['side']; age=now-a['start']; last=self.bars[-1]
            if age>=FRESH_SECS or side*(last.c-a['trigger'])<=0:
                self.active=None; a=None
            else:
                group=[x for x in self.bars if a['bucket']<=x.start<a['bucket']+300]
                if group:
                    o,h,l,c=_combined(group)
                    # A developing candle can reverse; remove immediately instead of claiming confirmation.
                    if not _solid(o,h,l,c,side): self.active=None; a=None
                    else:
                        a['body']=round(abs(c-o)/(h-l)*100,1)
                    if a is not None and now>=a['bucket']+300:
                        complete=(len(group)==5 and all(x.covered and x.n>=3 and x.last>=x.start+45 for x in group) and self.last_ts>=a['bucket']+300)
                        if complete: a['status']='SOLID 5m CONFIRMED (TICK PROXY)'
                        else: self.active=None; a=None
        if a is None:
            a=self._qualify(now)
            if a:
                self.active=a; self.cooldown[a['side']]=a['start']+COOLDOWN_SECS
        return dict(a) if a else None


class Monitor:
    def __init__(self):
        self.lock=threading.RLock(); self.allowed=set(); self.states={}; self.rows=[]; self.asof=None
        self.thread=None; self.stop=threading.Event(); self.windows=WindowBook(); self.sectors={}

    def configure(self,tickers,sectors=None):
        with self.lock:
            self.allowed={str(t).strip().upper() for t in tickers}
            if sectors is not None: self.sectors=dict(sectors)

    def reset(self):
        with self.lock:
            import time as clock
            self.windows.reset(clock.time())
            self.states.clear(); self.rows=[]; self.asof=None

    def ingest(self,ticker,ts,p,cum,vwap,prior,spread=None,recv=None,depth=None):
        if ticker not in self.allowed: return
        try:
            ts=float(ts); p=float(p); cum=int(cum); recv=float(recv if recv is not None else ts)
            vwap=float(vwap); prior=float(prior)
            if not all(isfinite(x) and x>0 for x in (ts,p,vwap,prior)) or cum<=0 or not 0<=recv-ts<=STALE_SECS or not _market(ts) or _at(ts).date()!=_at(recv).date(): return
            if spread is not None and (not isfinite(spread) or spread<0): spread=None
        except (ValueError,TypeError,OverflowError): return
        with self.lock:
            state=self.states.get(ticker)
            if state is None:
                state=self.states[ticker]=State()
            previous_cum=state.cum
            state.ingest(ts,p,cum,vwap,prior,spread,depth)
            if state.last_ts==ts and state.cum==cum and (previous_cum is None or cum>previous_cum):
                self.windows.tick(ticker,ts,p,spread,vwap)

    def step(self,now,connected=True):
        with self.lock:
            self.asof=now; self.rows=[]
            if not connected or not _market(now):
                if self.windows.moves:self.windows.reset(now)
                return
            day=_at(now)
            boundary=int(now)//60*60
            session_open=int(day.replace(hour=9,minute=15,second=0,microsecond=0).timestamp())
            returns={}
            for ticker,s in self.states.items():
                if ticker in self.allowed and s.day==day.date():
                    r=aligned_return(s,boundary,session_open,now)
                    if r is not None: returns[ticker]=r
            peers=PeerContext(self.allowed,self.sectors,returns)
            for ticker,s in self.states.items():
                if ticker not in self.allowed or s.day!=day.date(): continue
                a=s.evaluate(now)
                self.windows.evaluate(ticker,s,a,now)
                if a:
                    context=peers.relative(ticker)
                    context["depth"],context["depth_samples"]=sustained_depth(s.depth_samples,now)
                    a["institutional_context"]=context
                    self.windows.consider(ticker,a,s,now)
                    self.rows.append(dict(Ticker=ticker,Direction='BULLISH' if a['side']==1 else 'BEARISH',
                        **{'Signal (IST)':_at(a['detected']).strftime('%H:%M:%S'),'Age (sec)':int(now-a['start']),
                           'Stage':a['status'],'Price':round(a['price'],2),'5m Body %':a['body'],'1m Body %':a['minute_body'],
                           'Local RVOL':a['local'],'1m Value (Cr) approx':a['value'],'Window':a['window'],'Score':a['score']}))
            self.rows.sort(key=lambda x:(-x['Score'],x['Age (sec)'],x['Ticker']))
            self.windows.prune(now)

    def snapshot(self,tickers,now,connected):
        wanted=set(tickers)
        with self.lock:
            if not connected or not _market(now) or self.asof is None or not 0<=now-self.asof<=12: return [],0
            # UI never carries rows past expiry, even when background refresh is delayed.
            age_delta=now-self.asof
            rows=[dict(r,**{'Age (sec)':int(r['Age (sec)']+age_delta)}) for r in self.rows
                  if r['Ticker'] in wanted and r['Age (sec)']+age_delta<FRESH_SECS
                  and self.states[r['Ticker']].last_ts is not None and 0<=now-self.states[r['Ticker']].last_ts<=STALE_SECS]
            coverage=sum(1 for t,s in self.states.items() if t in wanted and s.last_ts is not None and 0<=now-s.last_ts<=STALE_SECS)
            return rows,coverage

    def window_snapshot(self,tickers,now,connected):
        with self.lock:
            if not connected or not _market(now) or self.asof is None or not 0<=now-self.asof<=12:return []
            return self.windows.rows(tickers,now,connected)

    def window_history(self,tickers):
        # Only callers with verified administrator access render these rows.
        wanted=set(tickers)
        with self.lock:
            return [dict(r) for r in self.windows.history if r["Ticker"] in wanted]

    def option_inputs(self, now):
        """Private observed cash context, copied under monitor lock, never future bars."""
        with self.lock:
            if not _market(now) or self.asof is None or not 0<=now-self.asof<=12:return [],[]
            seeds=[]
            for ticker,s in self.states.items():
                if ticker not in self.allowed or not s.bars or s.last_ts is None or not 0<=now-s.last_ts<=STALE_SECS:continue
                closed=[b for b in s.bars if b.start+60<=now and b.covered and b.n>=3 and b.last>=b.start+45]
                if closed and now-closed[-1].start<120:
                    b=closed[-1];activity=b.turnover
                else:
                    activity=0
                seeds.append((ticker,s.bars[-1].c,activity))
            seeds.sort(key=lambda x:(-x[2],x[0]))
            events=[]
            for m in self.windows.moves.values():
                s=self.states.get(m.ticker)
                price=s.bars[-1].c if s and s.bars and s.last_ts is not None and 0<=now-s.last_ts<=STALE_SECS else m.observed
                events.append(dict(ticker=m.ticker,price=price,side=m.side,detected=m.detected,
                    fresh_until=m.candle_start+FRESH_SECS,stage=m.stage,priority=m.priority))
            events.sort(key=lambda x:(-x["priority"],x["ticker"]))
            return [(t,p) for t,p,_ in seeds],events

    def start(self,tickers,feed,sectors=None):
        self.configure(tickers,sectors)
        with self.lock:
            if self.thread and self.thread.is_alive(): return
            def loop():
                import time as clock
                last_sub=0
                while not self.stop.is_set():
                    try:
                        now=clock.time(); d=_at(now)
                        if d.weekday()<5 and time(9,13)<=d.time()<time(15,30) and now-last_sub>=30:
                            feed.subscribe_momentum(tuple(self.allowed)); last_sub=now
                        self.step(now,feed.momentum_connected())
                    except Exception: LOG.exception('First candle monitor failed; retrying')
                    self.stop.wait(5)
            self.thread=threading.Thread(target=loop,daemon=True,name='imt-first-candle')
            self.thread.start()

MONITOR=Monitor()
