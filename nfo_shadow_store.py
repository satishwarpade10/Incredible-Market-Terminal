"""Private, opt-in SQLite research storage for NFO candles.
Broker history and observed WebSocket bars are deliberately separate.
Neither this store nor its research statistics changes customer rankings.
"""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
import sqlite3
import threading

import pandas as pd
import nse_calendar as nse

COLS=["Open","High","Low","Close","Volume"]
MINUTES={"5m":5}


def contract_key(c):
    """Exact contract identity, guarding against a recycled token."""
    return json.dumps([str(c.ticker),str(c.token),str(c.symbol),str(c.expiry),
                       float(c.strike),str(c.kind),int(c.lot)],separators=(",",":"))


def valid_rows(frame,tf,cutoff,known_at,expiry):
    """Return only complete, aligned, finite positive broker/observed bars.

    Reject duplicates rather than choose an arbitrary duplicate. Ignore any
    bars unknown by the wall-clock observation time, including partial bars.
    """
    if frame is None or frame.empty or tf not in ("5m","1d") or not set(COLS)<=set(frame):
        return []
    if not isinstance(frame.index,pd.DatetimeIndex):return []
    d=frame.loc[:,COLS].copy()
    d.index=d.index.tz_localize(nse.IST) if d.index.tz is None else d.index.tz_convert(nse.IST)
    if tf=="1d":d.index=d.index.normalize()
    d=d.loc[~d.index.duplicated(keep=False)].sort_index()
    cutoff=min(nse.as_ist(cutoff),nse.as_ist(known_at))
    rows=[]
    for stamp,row in d.iterrows():
        if pd.isna(stamp) or stamp.date()>expiry:continue
        bounds=nse.session(stamp.date())
        if not bounds:continue
        start,close=bounds
        if tf=="5m":
            if not start<=stamp<close or (stamp-start)%pd.Timedelta(minutes=5):continue
            end=min(stamp+pd.Timedelta(minutes=5),close)
        else:
            if stamp!=stamp.normalize():continue
            end=close
        if end>cutoff:continue
        try:o,h,l,c,v=map(float,row)
        except (ValueError,TypeError,OverflowError):continue
        if not (all(map(math.isfinite,(o,h,l,c,v))) and min(o,h,l,c)>0 and
                v>0 and v.is_integer() and h>=max(o,c) and l<=min(o,c)):continue
        rows.append((int(stamp.timestamp()),o,h,l,c,int(v)))
    return rows


class ResearchStore:
    def __init__(self,path):
        self.path=Path(path)
        self.path.parent.mkdir(parents=True,exist_ok=True)
        self.lock=threading.RLock()
        self.db=sqlite3.connect(str(self.path),timeout=2,check_same_thread=False)
        with self.db:
            self.db.execute("PRAGMA journal_mode=WAL")
            self.db.execute("""CREATE TABLE IF NOT EXISTS nfo_bars_v1 (
              source TEXT NOT NULL, contract TEXT NOT NULL, tf TEXT NOT NULL,
              ts INTEGER NOT NULL, o REAL NOT NULL,h REAL NOT NULL,l REAL NOT NULL,
              c REAL NOT NULL,v INTEGER NOT NULL, known REAL NOT NULL,
              PRIMARY KEY(source,contract,tf,ts))""")
            self.db.execute("CREATE INDEX IF NOT EXISTS nfo_bars_v1_ts ON nfo_bars_v1(ts)")
    def close(self):
        with self.lock:self.db.close()
    def _save(self,source,key,tf,rows,known):
        # A later conflicting broker correction replaces the old row only at
        # the later known time. Earlier as-of lookup then omits that row.
        self.db.executemany("""INSERT INTO nfo_bars_v1 VALUES(?,?,?,?,?,?,?,?,?,?)
          ON CONFLICT(source,contract,tf,ts) DO UPDATE SET
          o=excluded.o,h=excluded.h,l=excluded.l,c=excluded.c,v=excluded.v,known=excluded.known
          WHERE excluded.known>=nfo_bars_v1.known AND
          (excluded.o!=nfo_bars_v1.o OR excluded.h!=nfo_bars_v1.h OR
           excluded.l!=nfo_bars_v1.l OR excluded.c!=nfo_bars_v1.c OR excluded.v!=nfo_bars_v1.v)""",
          [(source,key,tf,*r,known) for r in rows])
    def broker(self,c,tf,frame,cutoff,known_at):
        rows=valid_rows(frame,tf,cutoff,known_at,c.expiry)
        if not rows:return 0
        with self.lock,self.db:self._save("broker",contract_key(c),tf,rows,nse.as_ist(known_at).timestamp())
        return len(rows)
    def observed(self,snapshots,cutoff,known_at):
        """Store completed candidates only; invalidate any later-disputed bar.
        A restart never turns an unverified snapshot into broker history.
        """
        known=nse.as_ist(known_at).timestamp()
        # Collector supplies exact completed rows already filtered by exchange
        # watermark and session. Validate again before durable storage.
        with self.lock,self.db:
            for c,frame,bad in snapshots:
                key=contract_key(c)
                self.db.executemany("DELETE FROM nfo_bars_v1 WHERE source='observed' AND contract=? AND tf='5m' AND ts=? AND known<=?",
                                    [(key,int(t),known) for t in bad])
                rows=valid_rows(frame,"5m",cutoff,known_at,c.expiry)
                self._save("observed",key,"5m",rows,known)
    def history(self,c,tf,cutoff,known_at,source="broker"):
        if source not in ("broker","observed") or tf not in ("5m","1d"):
            raise ValueError("unsupported research source/timeframe")
        end=min(nse.as_ist(cutoff),nse.as_ist(known_at))
        lookback=45 if tf=="1d" else 12
        with self.lock:
            rows=self.db.execute("""SELECT ts,o,h,l,c,v FROM nfo_bars_v1 WHERE
              source=? AND contract=? AND tf=? AND ts>=? AND ts<=? AND known<=? ORDER BY ts""",
              (source,contract_key(c),tf,int((end-pd.Timedelta(days=lookback)).timestamp()),
               int(end.timestamp()),nse.as_ist(known_at).timestamp())).fetchall()
        idx=pd.DatetimeIndex(pd.to_datetime([r[0] for r in rows],unit="s",utc=True)).tz_convert(nse.IST)
        d=pd.DataFrame([r[1:] for r in rows],index=idx,columns=COLS)
        valid=valid_rows(d,tf,end,known_at,c.expiry)
        out=pd.DataFrame([r[1:] for r in valid],columns=COLS,
             index=pd.DatetimeIndex(pd.to_datetime([r[0] for r in valid],unit="s",utc=True)).tz_convert(nse.IST))
        out.attrs["source"]="nfo_broker_history" if source=="broker" else "nfo_websocket_shadow"
        return out
    def parity(self,day,known_at):
        window=nse.session(day)
        if not window:return {"observed":0,"compared":0,"matches":0,"mismatches":0}
        start,end=(int(t.timestamp()) for t in window)
        known=nse.as_ist(known_at).timestamp()
        with self.lock:
            observed,compared,matches=self.db.execute("""SELECT COUNT(*),COUNT(b.ts),
               COALESCE(SUM(CASE WHEN b.ts IS NOT NULL AND ABS(a.o-b.o)<.00001
               AND ABS(a.h-b.h)<.00001 AND ABS(a.l-b.l)<.00001
               AND ABS(a.c-b.c)<.00001 AND a.v=b.v THEN 1 ELSE 0 END),0)
               FROM nfo_bars_v1 a LEFT JOIN nfo_bars_v1 b
               ON b.source='broker' AND b.tf='5m' AND a.contract=b.contract
               AND a.ts=b.ts AND b.known<=?
               WHERE a.source='observed' AND a.tf='5m' AND a.ts>=? AND a.ts<?
               AND a.known<=?""",(known,start,end,known)).fetchone()
        return dict(observed=observed,compared=compared,matches=matches,mismatches=compared-matches)
    def prune(self,now):
        end=nse.as_ist(now)
        with self.lock,self.db:
            self.db.execute("DELETE FROM nfo_bars_v1 WHERE ts<?",(int((end-pd.Timedelta(days=45)).timestamp()),))
            self.db.execute("DELETE FROM nfo_bars_v1 WHERE tf='5m' AND ts<?",(int((end-pd.Timedelta(days=15)).timestamp()),))


_STORE=None
_LOCK=threading.Lock()
def configured_store():
    """Explicit opt-in retention path: user must have rights to store NFO data.
    Place on an existing persistent mount for recovery across redeployments.
    """
    global _STORE
    path=os.environ.get("IMT_NFO_WS_STORE","").strip()
    if not path:return None
    with _LOCK:
        if _STORE is None:_STORE=ResearchStore(path)
        return _STORE
