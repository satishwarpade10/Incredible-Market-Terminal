"""Research-only live lifecycle of a detected underlying momentum move.

No option prices, predictions, trades or additional data requests. The reference
is the last actual cash trade observed at first detection, NOT a simulated fill.
The window uses wall-clock time from detection; a missing quote never becomes
an invented exit price. All mutations occur under the caller's monitor lock.
"""
from __future__ import annotations
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, time
from math import isfinite
from zoneinfo import ZoneInfo
from institutional_context import context_adjustment

IST = ZoneInfo("Asia/Kolkata")
ENTRY_MAX = 300
REVIEW = 1200
END = 1800
STALE = 15
RETAIN = 300
MAX_SPREAD = .15  # cash quote %, NOT option contract spread
MAX_CHASE = .30  # cash move beyond the detecting minute close, percentage points


@dataclass
class Move:
    ticker: str
    side: int
    detected: float
    candle_start: int
    trigger: float
    reference: float
    observed: float
    last: float
    priority: float
    spread: float
    milestone: float = .60
    entry_closed: bool = False
    stage: str = "Fresh"
    end: float | None = None
    reason: str = ""
    best: float = 0.0
    worst: float = 0.0
    review20: float | None = None
    review20_at: float | None = None
    review30: float | None = None
    review30_at: float | None = None
    context: dict = field(default_factory=dict)

    def signed(self, price):
        return self.side*(price/self.reference-1)*100

    def finish(self, now, reason, stage="Momentum weakened"):
        if self.end is None:
            self.end=now
            self.reason=reason
            self.stage=stage

    def checkpoint(self, horizon):
        # Capture last actually observed trade AT OR BEFORE the checkpoint.
        # An old tick or gap does not stand in for a 20/30-minute price.
        target=self.detected+horizon
        if not 0<=target-self.last<=STALE:
            return
        if horizon==REVIEW and self.review20_at is None:
            self.review20=self.signed(self.observed)
            self.review20_at=self.last
        elif horizon==END and self.review30_at is None:
            self.review30=self.signed(self.observed)
            self.review30_at=self.last

    def advance(self, now):
        if self.end is not None:return
        if now>=self.detected+REVIEW:self.checkpoint(REVIEW)
        if now>=self.detected+END:
            self.checkpoint(END)
            if self.review30_at is not None:
                self.finish(self.detected+END,"30-minute observation completed","Window ended")
            else:
                self.finish(self.detected+END,"no fresh cash trade at horizon","Data interrupted")
        elif now-self.last>STALE:
            self.finish(now,"cash trade feed stale","Data interrupted")
        elif now-self.detected>=REVIEW:
            self.stage="20-minute review"
        elif self.entry_closed or now-self.candle_start>=ENTRY_MAX:
            self.stage="Tracking"
        else:
            self.stage="Fresh"

    def tick(self, ts, price, spread, vwap):
        if self.end is not None or ts < self.last or ts < self.detected:return
        if ts-self.last>STALE:
            self.finish(ts,"cash trade continuity lost","Data interrupted")
            return
        # Checkpoints are captured before any later tick, with no look-ahead.
        if ts>self.detected+REVIEW:self.checkpoint(REVIEW)
        if ts>self.detected+END:
            self.checkpoint(END)
            self.finish(self.detected+END,"30-minute observation completed","Window ended")
            return
        self.observed=price
        self.last=ts
        cur=self.signed(price)
        self.best=max(self.best,cur)
        self.worst=min(self.worst,cur)
        if ts>=self.detected+REVIEW:self.checkpoint(REVIEW)
        if ts>=self.detected+END:
            self.checkpoint(END)
            self.finish(self.detected+END,"30-minute observation completed","Window ended")
            return
        if self.side*(price-self.trigger)<=0:
            self.finish(ts,"initial breakout level lost")
        elif vwap is not None and self.side*(price-vwap)<=0:
            self.finish(ts,"cash VWAP reclaimed against move")
        elif cur>=self.milestone-1e-9:
            # Measured underlying milestone, NOT an option premium/return target.
            self.finish(ts,"observed directional cash-move milestone reached","Milestone reached")
        elif ts-self.candle_start<ENTRY_MAX and (spread is None or spread>MAX_SPREAD):
            self.finish(ts,"cash quote spread no longer verified","Liquidity weakened")
        elif ts-self.candle_start<ENTRY_MAX and cur>MAX_CHASE:
            # Do not re-present a now-extended stock as a fresh entry. Continue tracking.
            self.entry_closed=True
            self.stage="Tracking"

    def public_row(self, now):
        duration=min(END,max(0,int((self.end if self.end is not None else now)-self.detected)))
        stamp=lambda t:datetime.fromtimestamp(t,IST).strftime("%H:%M:%S") if t is not None else None
        # No new live value on interrupted feed: last known quote has its own timestamp.
        alert_at=self.end if self.end is not None else (self.detected+REVIEW if self.stage=="20-minute review" else None)
        adjustment=context_adjustment(self.side,self.context)
        return {"Ticker":self.ticker,"Direction":"Rising" if self.side==1 else "Falling",
                "Stage":self.stage,"Observed at":stamp(self.detected),"Age (sec)":duration,
                "Reference cash (₹)":round(self.reference,2),"Last cash (₹)":round(self.observed,2),
                "Last trade":stamp(self.last),"Alert at":stamp(alert_at),"Cash move (%)":round((self.observed/self.reference-1)*100,3),
                "Score":round(self.priority,2),"Cash spread (%)":round(self.spread,4),
                "Shadow context score":round(self.priority+adjustment,2),
                "Shadow adjustment":adjustment,
                "Market-relative (pp)":self.context.get("market_pp"),
                "Sector-relative (pp)":self.context.get("sector_pp"),
                "Market peer count":self.context.get("market_peers"),
                "Sector peer count":self.context.get("sector_peers"),
                "Displayed depth imbalance":self.context.get("depth"),
                "Depth observations":self.context.get("depth_samples"),
                "Cash move milestone (%)":round(self.milestone,3),
                "MFE (%)":round(self.best,3),"MAE (%)":round(self.worst,3),
                "20m directional (%)":None if self.review20 is None else round(self.review20,3),
                "20m observed at":stamp(self.review20_at),
                "30m directional (%)":None if self.review30 is None else round(self.review30,3),
                "30m observed at":stamp(self.review30_at),"Reason":self.reason}


class WindowBook:
    def __init__(self):
        self.moves={}
        self.seen={}
        self.history=deque(maxlen=2000)

    def reset(self, now=None):
        # No resurrected opportunities after a reconnect. Keep session research
        # outcomes and duplicate guard in memory rather than silently losing them.
        when=now
        for m in self.moves.values():
            if m.end is None:
                if when is not None:m.advance(when)
                if m.end is None:m.finish(when if when is not None else m.last,"feed reset","Data interrupted")
            self.history.append(m.public_row(m.end))
        self.moves.clear()
        if now is not None:
            self.seen={k:v for k,v in self.seen.items() if now-v<END}

    def consider(self,ticker,a,state,now):
        if a is None:return
        key=(ticker,a["side"])
        if ticker in self.moves and self.moves[ticker].end is None:return
        if now-self.seen.get(key,float("-inf"))<END:return
        # Done by the first completed minute only while the first five-minute
        # candle is still fresh, and only when the complete 30m horizon fits.
        t=datetime.fromtimestamp(now,IST).time()
        if t>=time(15,0) or not 0<=now-a["detected"]<=15 or now-a["start"]>=ENTRY_MAX or state.last_ts is None or not 0<=now-state.last_ts<=STALE:return
        # A fresh, measured cash bid/ask spread is mandatory for this lane.
        spread=state.spread
        if spread is None or not isfinite(spread) or not 0<=spread<=MAX_SPREAD:return
        price=state.bars[-1].c
        if not isfinite(price) or price<=0:return
        chase=a["side"]*(price/a["price"]-1)*100
        if not 0<=chase<=MAX_CHASE or a["side"]*(price-a["trigger"])<=0:return
        # Reject a late blow-off candle; prefer expansion from a compact base.
        if a.get("move",0)>1.25 or a.get("bucket_move",0)>1.5:return
        # Underlying ranking heuristic, not an estimated win probability. Use
        # actual observed expansion, activity and cash spread; no future bars.
        expansion=a.get("expansion")
        compression=a.get("compression")
        pressure=a.get("pressure")
        priority=(a["score"] + min(a["value"],2.0)*2
                  + (min(expansion,3)*2 if expansion is not None else 0)
                  + (max(0,3-min(compression,3))*2 if compression is not None else 0)
                  + (min(pressure,3)*2 if pressure is not None else 0)
                  + 3*(1-spread/MAX_SPREAD) - 10*chase)
        old=self.moves.get(ticker)
        if old is not None:self.history.append(old.public_row(old.end or now))
        # Starting point is an experimental measured-move milestone derived
        # from the initial observed impulse. It is not a predicted target.
        milestone=max(.60,1.5*max(a.get("move",0),a.get("bucket_move",0)))
        self.moves[ticker]=Move(ticker,a["side"],now,a["start"],a["trigger"],price,price,state.last_ts,priority,spread,milestone=milestone,context=dict(a.get("institutional_context",{})))
        self.seen[key]=now

    def tick(self,ticker,ts,price,spread,vwap):
        m=self.moves.get(ticker)
        if m is not None:m.tick(ts,price,spread,vwap)

    def evaluate(self,ticker,state,a,now):
        m=self.moves.get(ticker)
        if m is None or m.end is not None:return
        m.advance(now)
        if m.end is not None:return
        # Once first-candle signal expires, tracking continues independently;
        # during initial candle, loss of the detector is an invalidation.
        if now-m.candle_start<ENTRY_MAX:
            if a is None or a["side"]!=m.side or a["start"]!=m.candle_start:
                m.finish(now,"first-candle confirmation weakened")
            elif m.signed(m.observed)>MAX_CHASE:
                m.entry_closed=True
                m.stage="Tracking"
            return
        # After the first candle: two completed counter-directional one-minute
        # bodies plus retracement of at least half observed favorable extension.
        bars=[b for b in state.bars if b.start+60<=now and b.covered and b.n>=3 and b.last>=b.start+45]
        if len(bars)>=2 and bars[-1].start==bars[-2].start+60 and now-bars[-1].start<120:
            if (all(m.side*(b.c-b.o)<0 for b in bars[-2:])
                    and m.best>=.25 and m.signed(m.observed)<=.5*m.best):
                m.finish(now,"two opposing completed candles and momentum retracement")
                return
        # Stalled follow-through: 10 minutes elapsed, little favorable progress,
        # and three genuinely completed consecutive minutes not advancing.
        if (now-m.detected>=600 and m.best<.25 and m.signed(m.observed)<=.10
                and len(bars)>=3 and bars[-1].start==bars[-2].start+60==bars[-3].start+120
                and now-bars[-1].start<120 and m.side*(bars[-1].c-bars[-3].o)<=0):
            m.finish(now,"no meaningful favorable follow-through and recent candles stalled","Momentum stalled")

    def rows(self, tickers, now, connected):
        if not connected:return []
        wanted=set(tickers)
        rows=[]
        for ticker,m in self.moves.items():
            if ticker not in wanted:continue
            m.advance(now)
            if m.end is not None and now-m.end>=RETAIN:continue
            rows.append(m.public_row(now))
        order={"Fresh":0,"Tracking":1,"20-minute review":2,"Momentum weakened":3,
               "Liquidity weakened":3,"Data interrupted":3,"Window ended":3,"Milestone reached":3,"Momentum stalled":3}
        rows.sort(key=lambda r:(order.get(r["Stage"],9),-r["Score"],r["Age (sec)"],r["Ticker"]))
        return rows

    def prune(self,now):
        for ticker,m in list(self.moves.items()):
            if m.end is not None and now-m.end>=RETAIN:
                self.history.append(m.public_row(m.end))
                del self.moves[ticker]
        self.seen={k:v for k,v in self.seen.items() if now-v<END}
