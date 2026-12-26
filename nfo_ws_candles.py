"""NFO WebSocket candle collector: read-only shadow, disabled by default.

OHLCV derived from observed SNAP_QUOTE trade packets, NOT exchange-certified
historical bars. Only release candidates with a valid volume chain, known
subscription coverage and a post-boundary exchange watermark. A provider may
coalesce trades; a volume delta larger than last traded quantity invalidates
the affected interval. Reconnects and incomplete intervals never create bars.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from math import isfinite
import os
import threading
import time
import logging
import pandas as pd
import nse_calendar as nse

LOG = logging.getLogger("imt.nfo_ws_shadow")
COLS = ["Open","High","Low","Close","Volume"]
WIDTH = 300
MAX_CONTRACTS = 340
MAX_SOCKET_TOKENS = 800
MAX_PACKET_DELAY = 10
MAX_CHAIN_GAP = 30


def enabled():
    return os.environ.get("IMT_NFO_WS_SHADOW","").strip().lower() in ("1","true","yes")


def _integer(value):
    try:
        number = float(value)
        return int(number) if isfinite(number) and number.is_integer() and number >= 0 else None
    except (ValueError,TypeError,OverflowError):
        return None


def _stamp(value):
    raw = _integer(value)
    return raw/1000 if raw is not None and raw > 10**12 else None


def _window(day):
    window=nse.session(day)
    return tuple(x.timestamp() for x in window) if window else None


@dataclass
class Bar:
    o: int
    h: int
    l: int
    c: int
    volume: int
    def update(self,p,q):
        self.h=max(self.h,p); self.l=min(self.l,p)
        self.c=p; self.volume+=q
    def row(self):
        return (self.o/100,self.h/100,self.l/100,self.c/100,self.volume)


@dataclass
class Tape:
    contract: object
    registered: float
    start: float
    close: float
    bars: dict = field(default_factory=dict)
    bad: set = field(default_factory=set)
    watermark: float = 0.
    last_exchange: float | None = None
    last_trade: float | None = None
    last_volume: int | None = None
    last_price: int | None = None
    packets: int = 0

    def bucket(self,t):
        return self.start+int((t-self.start)//WIDTH)*WIDTH

    def invalidate_range(self,a,b):
        if b < self.start or a >= self.close: return
        first=self.bucket(max(a,self.start))
        last=self.bucket(min(b,self.close-0.001))
        self.bad.update(range(int(first),int(last)+1,WIDTH))

    def disconnect(self,now):
        self.invalidate_range(self.last_exchange if self.last_exchange is not None else self.registered,now)
        self.last_exchange=self.last_trade=self.last_volume=self.last_price=None
        self.registered=now

    def ingest(self,msg,now):
        ex=_stamp(msg.get("exchange_timestamp"))
        tr=_stamp(msg.get("last_traded_timestamp"))
        p=_integer(msg.get("last_traded_price"))
        v=_integer(msg.get("volume_trade_for_the_day"))
        qty=_integer(msg.get("last_traded_quantity"))
        if ex is None or tr is None or p is None or not p or v is None or qty is None:
            return False
        # Only valid session trade times. A closing quote may watermark the
        # last candle shortly after its end, but it cannot add post-close trades.
        if not self.start <= tr < self.close or not tr <= ex <= self.close+MAX_PACKET_DELAY:
            return False
        if ex < self.registered or not -1 <= now-ex <= MAX_PACKET_DELAY or tr>now+1:
            return False
        self.packets+=1
        slot=self.bucket(tr)
        if self.last_exchange is None:
            # At session open accept a demonstrated first trade (day volume
            # equals last quantity). Otherwise establish baseline, not a bar.
            at_open=(self.registered<=self.start and tr-self.start<=MAX_CHAIN_GAP
                     and v==qty and qty>0)
            if at_open:
                self.bars[slot]=Bar(p,p,p,p,qty)
            else:
                self.invalidate_range(self.registered,tr)
                self.bad.add(slot)
        elif ex < self.last_exchange or tr < self.last_trade or v < self.last_volume:
            self.invalidate_range(min(tr,self.last_trade),max(ex,self.last_exchange))
            return False
        else:
            if ex-self.last_exchange>MAX_CHAIN_GAP:
                self.invalidate_range(self.last_exchange,ex)
            delta=v-self.last_volume
            if delta:
                if qty!=delta or qty<=0:
                    # Cannot know whether a missing print occurred in the old
                    # or new bar, so invalidate both.
                    self.invalidate_range(self.last_trade,tr)
                else:
                    bar=self.bars.get(slot)
                    if bar is None: self.bars[slot]=Bar(p,p,p,p,qty)
                    else: bar.update(p,qty)
            elif tr!=self.last_trade or p!=self.last_price:
                self.invalidate_range(self.last_trade,tr)
        self.last_exchange=ex;self.last_trade=tr
        self.last_volume=v;self.last_price=p
        self.watermark=max(self.watermark,ex)
        return True

    def completed(self,cutoff):
        end=min(cutoff,self.close,self.watermark)
        return {k:b.row() for k,b in self.bars.items()
                if k not in self.bad and min(k+WIDTH,self.close)<=end and b.volume>0}


class Collector:
    def __init__(self):
        self.lock=threading.RLock()
        self.day=None;self.tapes={};self.compare_ok=0;self.compare_bad=0
        self.compared=set()

    def register(self,contracts,day,now):
        window=_window(day)
        if window is None:return
        with self.lock:
            if self.day!=day:
                self.day=day;self.tapes={};self.compare_ok=self.compare_bad=0;self.compared=set()
            for c in contracts:
                if c.expiry<=day or c.kind not in ("CE","PE") or not str(c.token).isdigit():continue
                token=str(c.token)
                old=self.tapes.get(token)
                if old is not None:
                    if old.contract!=c:old.disconnect(now)
                    continue
                if len(self.tapes)>=MAX_CONTRACTS:break
                self.tapes[token]=Tape(c,now,*window)

    def disconnect(self,now):
        with self.lock:
            for tape in self.tapes.values():tape.disconnect(now)

    def ingest(self,msg,now):
        if msg.get("exchange_type")!=2 or msg.get("subscription_mode")!=3:return False
        with self.lock:
            tape=self.tapes.get(str(msg.get("token","")).strip())
            return bool(tape and tape.ingest(msg,now))

    def frame(self,contract,cutoff):
        cutoff=nse.as_ist(cutoff)
        with self.lock:
            tape=self.tapes.get(str(contract.token))
            if not tape or tape.contract!=contract or self.day!=cutoff.date():return pd.DataFrame(columns=COLS)
            rows=tape.completed(cutoff.timestamp())
        idx=pd.DatetimeIndex(pd.to_datetime(sorted(rows),unit="s",utc=True)).tz_convert(nse.IST)
        d=pd.DataFrame([rows[k] for k in sorted(rows)],index=idx,columns=COLS)
        d.attrs["source"]="nfo_websocket_shadow"
        return d

    def snapshots(self,cutoff):
        """Copy complete observations and invalidated slots under the tape lock.
        Disk I/O belongs to the worker, never to the per-tick callback.
        """
        cutoff=nse.as_ist(cutoff)
        with self.lock:
            if self.day!=cutoff.date():return []
            captured=[(t.contract,t.completed(cutoff.timestamp()),tuple(t.bad))
                      for t in self.tapes.values()]
        out=[]
        for c,rows,bad in captured:
            idx=pd.DatetimeIndex(pd.to_datetime(sorted(rows),unit="s",utc=True)).tz_convert(nse.IST)
            out.append((c,pd.DataFrame([rows[k] for k in sorted(rows)],index=idx,columns=COLS),bad))
        return out

    def contracts(self):
        with self.lock:return [t.contract for t in self.tapes.values()]

    def compare_history(self,contract,historical,cutoff):
        """Track exact broker agreement by bar, never alter broker or ranking."""
        if historical is None or historical.empty or not set(COLS)<=set(historical):return
        live=self.frame(contract,cutoff)
        if live.empty:return
        hist=historical.copy()
        if not isinstance(hist.index,pd.DatetimeIndex):return
        hist.index=hist.index.tz_localize(nse.IST) if hist.index.tz is None else hist.index.tz_convert(nse.IST)
        hist=hist.loc[~hist.index.duplicated(keep=False),COLS]
        with self.lock:
            for stamp in live.index.intersection(hist.index):
                key=(str(contract.token),stamp)
                if key in self.compared:continue
                l=live.loc[stamp];h=hist.loc[stamp]
                try:match=all(abs(float(l[x])-float(h[x]))<.00001 for x in COLS)
                except (ValueError,TypeError):match=False
                self.compared.add(key)
                if match:self.compare_ok+=1
                else:self.compare_bad+=1

    def status(self,now):
        with self.lock:
            return {"contracts":len(self.tapes),
                    "received":sum(t.packets>0 for t in self.tapes.values()),
                    "fresh":sum(t.last_exchange is not None and 0<=now-t.last_exchange<=MAX_PACKET_DELAY for t in self.tapes.values()),
                    "candidate_bars":sum(len(t.completed(now)) for t in self.tapes.values()),
                    "broker_matches":self.compare_ok,"broker_mismatches":self.compare_bad}


def reference_plan(daily,catalog,allowed,now):
    """Same previous-session-close/strike rules as existing strict ranking."""
    from premium_candle_rank import prior_close, reference_contract
    now=nse.as_ist(now)
    if not nse.session(now.date()):return []
    # Optional test allowlist: scope only the shadow collector, never the
    # existing customer ranking, cash feed, or legacy option pilot.
    scope=os.environ.get("IMT_NFO_WS_SHADOW_SYMBOLS","").strip()
    eligible=set(allowed)
    if scope:
        selected={x.strip().upper().removesuffix(".NS") for x in scope.split(",") if x.strip()}
        eligible={x for x in eligible if x.upper().removesuffix(".NS") in selected}
    out=[]
    for ticker in sorted(eligible):
        anchor=prior_close(daily,ticker,now)
        if anchor is None:continue
        for side in ("CE","PE"):
            c=reference_contract(catalog.get(ticker,()),anchor,side,now.date())
            if c is not None:out.append(c)
    return list({c.token:c for c in out}.values())[:MAX_CONTRACTS]


SHADOW=Collector()
