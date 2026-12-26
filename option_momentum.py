"""Verify real NFO option premiums alongside cash momentum.

No orders, option-chain REST polling, implied Greeks, assumed fills or FII/DII
identity. A bounded subset is warmed on the existing WebSocket; missing data
never becomes a signal. Experimental thresholds need live validation.
"""
from __future__ import annotations
from collections import deque
from dataclasses import dataclass
from datetime import datetime, date, time, timedelta
from math import isfinite
import logging
import threading
from zoneinfo import ZoneInfo
from institutional_context import parse_book, positive

IST = ZoneInfo("Asia/Kolkata")
LOG = logging.getLogger("imt.option_research")
MAX_TOKENS = 48  # unique NFO instruments per session/socket; no churn
WARM_STOCKS = 6
MAX_SPREAD = 3.0  # % of displayed option midpoint, research threshold
MIN_CHANGE = 2.0  # % observed premium rise, not projected profit
STALE = 15

def market(ts):
    d = datetime.fromtimestamp(ts, IST)
    return d.weekday()<5 and time(9,15)<=d.time()<time(15,30)

def day_at(ts): return datetime.fromtimestamp(ts, IST).date()
def clock(ts): return datetime.fromtimestamp(ts, IST).strftime("%H:%M:%S") if ts is not None else None

@dataclass(frozen=True)
class Contract:
    ticker: str
    token: str
    symbol: str
    expiry: date
    strike: float
    kind: str
    lot: int

def contract_from_record(r, allowed, today):
    """Angel equity option strikes are in paise; independently cross-check symbol."""
    try:
        if r.get("exch_seg")!="NFO" or r.get("instrumenttype")!="OPTSTK": return None
        name=str(r["name"]).upper(); ticker=name+".NS"
        if ticker not in allowed: return None
        expiry=datetime.strptime(str(r["expiry"]).upper(),"%d%b%Y").date()
        # Exclude same-day and next-day expiry for this small pilot.
        if expiry<=today+timedelta(days=1): return None
        strike=positive(r["strike"]); lot=positive(r["lotsize"])
        symbol=str(r["symbol"]).upper(); token=str(r["token"]).strip()
        kind=symbol[-2:]; prefix=name+expiry.strftime("%d%b%y").upper()
        if kind not in ("CE","PE") or not symbol.startswith(prefix) or not token.isdigit() or not strike or not lot or not lot.is_integer(): return None
        encoded=positive(symbol[len(prefix):-2])
        if encoded is None or abs(encoded-strike/100)>1e-6: return None
        return Contract(ticker,token,symbol,expiry,strike/100,kind,int(lot))
    except (KeyError,TypeError,ValueError,AttributeError,OverflowError): return None

def build_catalog(records,allowed,today):
    """Only the nearest eligible expiry per stock; reject ambiguous token records."""
    groups={}; expiries={}
    for r in records:
        c=contract_from_record(r,allowed,today)
        if c is None: continue
        if c.ticker not in expiries or c.expiry<expiries[c.ticker]:
            groups[c.ticker]=[];expiries[c.ticker]=c.expiry
        if c.expiry==expiries[c.ticker]:groups[c.ticker].append(c)
    tokens={}; bad=set()
    for vals in groups.values():
        for c in vals:
            if c.token in tokens and tokens[c.token]!=c: bad.add(c.token)
            tokens[c.token]=c
    return {t:tuple(c for c in dict.fromkeys(vals) if c.token not in bad) for t,vals in groups.items()}

def near_contracts(contracts,price,kind):
    """ATM plus one nearby ITM, no far-OTM picks. Max 3% strike distance."""
    if not positive(price):return []
    vals=[c for c in contracts if c.kind==kind and abs(c.strike/price-1)<=.03]
    if not vals:return []
    atm=min(vals,key=lambda c:(abs(c.strike-price),c.strike))
    itm=[c for c in vals if c.token!=atm.token and (c.strike<price if kind=="CE" else c.strike>price)]
    return [atm]+([min(itm,key=lambda c:abs(c.strike-price))] if itm else [])

def _epoch_ms(raw):
    x=positive(raw)
    return x/1000 if x and x>1e12 else None

@dataclass(frozen=True)
class Quote:
    exchange: float
    trade: float
    received: float
    ltp: float
    bid: float
    ask: float
    volume: float
    oi: float | None
    @property
    def mid(self):return (self.bid+self.ask)/2
    @property
    def spread(self):return (self.ask-self.bid)/self.mid*100

def decode_quote(message,now):
    """Only genuine recent NFO SNAP_QUOTE packets and flagged bid/ask."""
    try:
        if message.get("exchange_type")!=2 or message.get("subscription_mode")!=3:return None
        ex=_epoch_ms(message.get("exchange_timestamp")); trade=_epoch_ms(message.get("last_traded_timestamp"))
        if ex is None or trade is None or not (0<=now-ex<=10 and 0<=now-trade<=STALE and trade<=ex):return None
        if not market(trade) or day_at(trade)!=day_at(now):return None
        p=positive(message.get("last_traded_price"));vol=positive(message.get("volume_trade_for_the_day"))
        book=parse_book(message)
        if p is None or vol is None or not vol.is_integer() or book is None or book.bid_qty is None or book.ask_qty is None:return None
        return Quote(ex,trade,now,p/100,book.bid,book.ask,vol,positive(message.get("open_interest")))
    except (AttributeError,TypeError,ValueError,OverflowError):return None

class Tape:
    def __init__(self):self.latest=None;self.trades=deque(maxlen=240)
    def ingest(self,q):
        if q is None:
            self.latest=None;self.trades.clear();return
        prior=self.trades[-1] if self.trades else None
        if prior and (q.exchange<prior.exchange or q.trade<prior.trade):return
        if self.latest and q.exchange<self.latest.exchange:return
        if prior and (q.volume<prior.volume or q.trade-prior.trade>30):
            self.trades.clear();prior=None
        if prior and q.volume==prior.volume and (q.trade!=prior.trade or q.ltp!=prior.ltp):
            # Inconsistent packet is not an independent trade observation.
            self.latest=None;self.trades.clear();return
        self.latest=q
        if prior is None or (q.volume>prior.volume and q.trade>prior.trade):
            self.trades.append(q)
    def fresh(self,now):
        q=self.latest
        return q if q and 0<=now-q.received<=STALE and 0<=now-q.exchange<=STALE and 0<=now-q.trade<=STALE else None
    def confirmation(self,now):
        """Compare observed two-sided quotes and actual trade samples, no simulated fills."""
        q=self.fresh(now)
        if q is None or q.spread>MAX_SPREAD:return None
        prior=[p for p in self.trades if 45<=q.trade-p.trade<=90 and p.exchange<=q.exchange]
        if not prior:return None
        base=min(prior,key=lambda p:abs(q.trade-p.trade-60))
        seq=[p for p in self.trades if base.trade<=p.trade<=q.trade]
        if len(seq)<3 or any(b.trade-a.trade>30 for a,b in zip(seq,seq[1:])) or q.trade-seq[-1].trade>15:return None
        if base.spread>MAX_SPREAD or q.volume<=base.volume or q.bid<=base.ask:return None
        mid_ch=(q.mid/base.mid-1)*100; trade_ch=(q.ltp/base.ltp-1)*100
        if min(mid_ch,trade_ch)<MIN_CHANGE:return None
        score=min(10,mid_ch)+min(10,trade_ch)-2*q.spread
        return dict(quote=q,mid_change=mid_ch,trade_change=trade_ch,volume_change=q.volume-base.volume,
                    oi_change=None if q.oi is None or base.oi is None else q.oi-base.oi,score=score)

class OptionResearch:
    def __init__(self):
        self.lock=threading.RLock();self.catalog={};self.contracts={};self.tapes={};self.events={};self.asof=None
        self.day=None;self.status="Waiting for live cash feed";self.thread=None
    def reset_feed(self):
        with self.lock:
            # Keep the same daily token budget across reconnects, discard all quote history.
            self.tapes.clear()
            for e in self.events.values():
                if not e.get("ended"):
                    self.finish(e,"Data interrupted",self.asof or e["detected"])
            self.asof=None
    @staticmethod
    def finish(e,status,now):
        e.update(status=status,ended=True,ended_at=now)
    def new_day(self,d):
        with self.lock:
            if self.day!=d:
                self.day=d;self.catalog={};self.contracts.clear();self.tapes.clear();self.events.clear();self.asof=None
    def ingest(self,message,now):
        token=str(message.get("token","")).strip().strip('"')
        with self.lock:
            if token not in self.contracts:return
            self.tapes.setdefault(token,Tape()).ingest(decode_quote(message,now))
    def wanted(self,seeds,events,now):
        with self.lock:
            # Reserve subscription capacity for the user's three momentum windows.
            t=datetime.fromtimestamp(now,IST).time()
            cap=18 if t<time(11,0) else 32 if t<time(13,0) else MAX_TOKENS
            room=max(0,cap-len(self.contracts))
            flagged=[]
            for e in events:
                if e["stage"]=="Fresh" and now<e["fresh_until"]:
                    flagged.extend(near_contracts(self.catalog.get(e["ticker"],()),e["price"],"CE" if e["side"]==1 else "PE"))
            selected=list(dict.fromkeys(c for c in flagged if c.token not in self.contracts))[:room]
            # Warm only a limited subset once per direction. Reserve six tokens
            # for newly detected moves in the current window; no subscription churn.
            warm_room=max(0,room-len(selected)-6)
            already={(c.ticker,c.kind) for c in (*self.contracts.values(),*selected)}
            warm=[]
            for ticker,price in seeds[:WARM_STOCKS]:
                for kind in ("CE","PE"):
                    if (ticker,kind) not in already:
                        warm.extend(near_contracts(self.catalog.get(ticker,()),price,kind)[:1])
            return selected+list(dict.fromkeys(c for c in warm if c.token not in self.contracts))[:warm_room]
    def register(self,contracts):
        with self.lock:
            for c in contracts:
                self.contracts[c.token]=c;self.tapes.setdefault(c.token,Tape())
    def evaluate(self,events,now):
        with self.lock:
            self.asof=now
            for x in events:
                key=(x["ticker"],x["detected"])
                e=self.events.get(key)
                live=x["stage"] in ("Fresh","Tracking","20-minute review")
                if e is None:
                    if x["stage"]!="Fresh":continue
                    e=self.events[key]=dict(ticker=x["ticker"],detected=x["detected"],kind="CE" if x["side"]==1 else "PE",status="Awaiting verified premium",ended=False,ended_at=None,token=None,confirmed=None)
                if e["ended"]:continue
                if not live or now>=x["detected"]+1800:
                    self.finish(e,"Cash "+x["stage"] if not live else "30-minute window ended",now)
                    continue
                if e["token"] is None:
                    if x["stage"]!="Fresh" or now>=x["fresh_until"]:
                        self.finish(e,"No timely option confirmation",now);continue
                    valid=[]
                    for c in near_contracts(self.catalog.get(x["ticker"],()),x["price"],e["kind"]):
                        tape=self.tapes.get(c.token)
                        result=tape.confirmation(now) if tape else None
                        if result:valid.append((result["score"],c,result))
                    if not valid:continue
                    _,c,r=max(valid,key=lambda y:(y[0],y[1].token))
                    q=r["quote"]
                    e.update(token=c.token,contract=c,confirmed=now,reference_mid=q.mid,peak=q.mid,quote=q,
                             confirmation_change=r["mid_change"],confirmation_trade_change=r["trade_change"],
                             activity=r["volume_change"],oi_change=r["oi_change"],score=r["score"],status="Premium confirmed (research)")
                else:
                    tape=self.tapes.get(e["token"]);q=tape.fresh(now) if tape else None
                    if q is None:self.finish(e,"Option quote interrupted",now);continue
                    e["quote"]=q;e["peak"]=max(e["peak"],q.mid)
                    if q.spread>MAX_SPREAD:self.finish(e,"Option liquidity review",now)
                    elif q.mid<=e["reference_mid"]*.96 or (e["peak"]>=e["reference_mid"]*1.03 and q.mid<=e["peak"]*.98):
                        self.finish(e,"Premium weakening review",now)
                    elif now-x["detected"]>=1200:e["status"]="20-minute review"
                    else:e["status"]="Tracking premium"
            # Stopped/removed cash observation must never silently continue.
            known={(x["ticker"],x["detected"]) for x in events}
            for k,e in list(self.events.items()):
                if k not in known and not e["ended"]:self.finish(e,"Cash observation ended",now)
                if now-e["detected"]>2100:del self.events[k]
    def coverage(self,now,connected):
        """Neutral actual quote coverage for authorized viewers, no strategy data."""
        with self.lock:
            if not connected or not market(now) or self.asof is None or not 0<=now-self.asof<=15:
                return False,0,0
            return True,sum(t.fresh(now) is not None for t in self.tapes.values()),len(self.contracts)
    def snapshot(self,now,connected):
        with self.lock:
            status=self.status if connected else "WebSocket unavailable"
            if not connected or not market(now) or self.asof is None or not 0<=now-self.asof<=15:return status,[]
            rows=[]
            for e in self.events.values():
                q=e.get("quote");c=e.get("contract")
                # Ended observations carry explicitly timestamped last known quotes.
                if not e["ended"] and c:
                    # Use current tape, not a previously evaluated quote. Do not
                    # publish an active observation when the book has gone stale
                    # or has already breached a review threshold between steps.
                    tape=self.tapes.get(c.token)
                    q=tape.fresh(now) if tape else None
                    if q and (q.spread>MAX_SPREAD or q.mid<=e["reference_mid"]*.96 or
                              (e["peak"]>=e["reference_mid"]*1.03 and q.mid<=e["peak"]*.98)):
                        q=None
                rows.append({"Stock":e["ticker"],"Cash detected (IST)":clock(e["detected"]),"Status":e["status"],
                    "Contract":c.symbol if c else None,"Expiry":str(c.expiry) if c else None,"Strike":c.strike if c else None,
                    "Lot size":c.lot if c else None,"Confirmed (IST)":clock(e["confirmed"]),"Alert at (IST)":clock(e.get("ended_at")),
                    "Last bid":q.bid if q else None,"Last ask":q.ask if q else None,"Last premium":q.ltp if q else None,
                    "Quote time (IST)":clock(q.exchange) if q else None,"Option trade time (IST)":clock(q.trade) if q else None,
                    "Spread (%)":round(q.spread,2) if q else None,"OI (raw)":q.oi if q else None,
                    "Confirmation premium change (%)":round(e["confirmation_change"],2) if c else None,
                    "Confirmation trade change (%)":round(e["confirmation_trade_change"],2) if c else None,
                    "Sampled volume change (raw)":e.get("activity"),"Sampled OI change (raw)":e.get("oi_change"),
                    "Midpoint vs confirmation (%)":round((q.mid/e["reference_mid"]-1)*100,2) if q and c else None,
                    "Research score":round(e["score"],2) if c else None,"Ended":e["ended"]})
            rows.sort(key=lambda r:(r["Ended"],r["Research score"] is None,-(r["Research score"] or 0),r["Stock"]))
            return status,rows
    def start(self,feed,monitor,load_catalog):
        if self.thread and self.thread.is_alive():return
        def loop():
            import time as wall
            last_load=last_sub=0;loaded_day=None
            while True:
                now=wall.time()
                try:
                    connected=feed.momentum_connected()
                    if market(now) and connected:
                        d=day_at(now);self.new_day(d)
                        seeds,events=monitor.option_inputs(now)
                        if seeds and loaded_day!=d and now-last_load>=600:
                            last_load=now;self.status="Loading public option instrument master"
                            catalog=load_catalog(set(monitor.allowed),d)
                            if catalog:
                                with self.lock:self.catalog=catalog
                                loaded_day=d
                            else:self.status="Option instrument master unavailable"
                            # Download may span several candles; use new cash snapshot,
                            # not the pre-download observation/timestamp.
                            now=wall.time()
                            seeds,events=monitor.option_inputs(now)
                        if loaded_day==d and market(now) and day_at(now)==d and feed.momentum_connected():
                            if now-last_sub>=15:
                                want=self.wanted(seeds,events,now)
                                feed.subscribe_option_research(want,d)
                                last_sub=now
                            with self.lock:
                                valid=sum(t.fresh(now) is not None for t in self.tapes.values())
                                self.status=f"Private NFO research: {len(self.contracts)}/{MAX_TOKENS} requested · {valid} fresh two-sided quotes"
                            self.evaluate(events,now)
                    else:self.status="Waiting for live market and WebSocket"
                except Exception:
                    self.status="Option research temporarily unavailable"
                    LOG.exception("Option research loop failed; cash scanner unaffected")
                wall.sleep(5)
        self.thread=threading.Thread(target=loop,daemon=True,name="imt-option-research")
        self.thread.start()

PILOT=OptionResearch()
