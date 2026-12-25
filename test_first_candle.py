import unittest
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from unittest.mock import patch
import numpy as np
import pandas as pd
from first_candle_momentum import Monitor,State,_solid,window
from intraday_acceleration import latest_acceleration
COLS=["Open","High","Low","Close","Volume"]

IST=ZoneInfo('Asia/Kolkata')
def ts(t,date='2026-12-24'):return datetime.fromisoformat(date+' '+t).replace(tzinfo=IST).timestamp()
T='TEST.NS'

def inject(m,start,prices,cum=0,vol=10000,side=1):
    for sec,p in zip((0,15,30,45,55),prices):
        cum+=vol//5
        m.ingest(T,start+sec,p,cum,99.8 if side==1 else 100.2,100,0.025,start+sec)
    return cum

def setup(m,start,side=1):
    cum=0
    for j in range(6):
        pr=[100,100.05,99.95,100.01,100.02]
        if side==-1:pr=[200-p for p in pr]
        cum=inject(m,start-360+j*60,pr,cum,10000,side)
    return cum

def do_signal(m,start,side=1,wick=False,low=False,wide=False):
    cum=setup(m,start,side) if start!=ts('09:15') else 0
    pr=[100,100.1,100.2,100.3,100.4] if not wick else [100,100.2,100.9,100.2,100.1]
    if side==-1:pr=[200-p for p in pr]
    cum=inject(m,start,pr,cum,5000 if low else 50000,side)
    m.ingest(T,start+61,pr[-1],cum+100,99.8 if side==1 else 100.2,100,.25 if wide else .025,start+61)
    m.step(start+61)
    return m.snapshot([T],start+61,True)[0]

class TestFirst(unittest.TestCase):
    def setUp(self):self.m=Monitor();self.m.configure([T])
    def test_opening(self):
        rows=do_signal(self.m,ts('09:15'));self.assertEqual(len(rows),1,rows);self.assertEqual(rows[0]['Window'],'OPENING');self.assertIsNone(rows[0]['Local RVOL']);self.assertIn('DEVELOPING',rows[0]['Stage']);self.assertEqual(rows[0]['Signal (IST)'],'09:16:01')
    def test_midday_long(self):
        rows=do_signal(self.m,ts('11:00'));self.assertEqual(len(rows),1,rows);self.assertEqual(rows[0]['Direction'],'BULLISH');self.assertEqual(rows[0]['Window'],'MIDDAY');self.assertEqual(rows[0]['Local RVOL'],5)
    def test_afternoon_short(self):
        rows=do_signal(self.m,ts('13:00'),-1);self.assertEqual(len(rows),1,rows);self.assertEqual(rows[0]['Direction'],'BEARISH');self.assertEqual(rows[0]['Window'],'AFTERNOON')
    def test_other_window(self):self.assertEqual(do_signal(self.m,ts('10:00'))[0]['Window'],'OTHER')
    def test_wick_reject(self):self.assertEqual(do_signal(self.m,ts('11:00'),wick=True),[])
    def test_low_turnover(self):self.assertEqual(do_signal(self.m,ts('11:00'),low=True),[])
    def test_wide_spread(self):self.assertEqual(do_signal(self.m,ts('11:00'),wide=True),[])
    def test_stale_disconnected(self):
        start=ts('11:00');self.assertTrue(do_signal(self.m,start));self.assertEqual(self.m.snapshot([T],start+61,False)[0],[]);self.assertEqual(self.m.snapshot([T],start+80,True)[0],[])
    def test_no_duplicate_or_out_of_order(self):
        start=ts('11:00');cum=setup(self.m,start);state=self.m.states[T];n=len(state.bars);prev=state.last_ts
        self.m.ingest(T,prev,120,cum,99.8,100,.02,prev);self.m.ingest(T,prev-5,120,cum+500,99.8,100,.02,prev);self.assertEqual(len(state.bars),n);self.assertEqual(state.cum,cum);self.assertEqual(state.last_ts,prev)
    def test_restart_gap_cannot_attrib_volume(self):
        start=ts('11:00');cum=setup(self.m,start);self.m.ingest(T,start+300,101,cum+500000,100,100,.02,start+300);s=self.m.states[T];self.assertEqual(len(s.bars),1);self.assertEqual(s.bars[-1].vol,0);self.assertFalse(s.bars[-1].covered)
    def test_invalidation(self):
        start=ts('11:00');self.assertTrue(do_signal(self.m,start));s=self.m.states[T];self.m.ingest(T,start+65,99,s.cum+100,99.8,100,.02,start+65);self.m.step(start+65);self.assertEqual(self.m.snapshot([T],start+65,True)[0],[])
    def test_expiry(self):
        start=ts('11:00');self.assertTrue(do_signal(self.m,start));s=self.m.states[T];cum=s.cum
        # Continuously rising prices, first signal still expires after its 5m age.
        for j in range(1,5):
            for sec in (10,25,40,55):
                cum+=1000;p=100.4+j*.08+sec*.0005; t=start+60*j+sec;self.m.ingest(T,t,p,cum,99.8,100,.02,t);self.m.step(t)
        self.m.ingest(T,start+300,100.8,cum+1000,99.8,100,.02,start+300);self.m.step(start+300);self.assertEqual(self.m.snapshot([T],start+300,True)[0],[])
    def test_completed_5m_confirmed_if_still_fresh(self):
        start=ts('11:02');cum=setup(self.m,start)
        cum=inject(self.m,start,[100,100.1,100.2,100.3,100.4],cum,50000)
        self.m.ingest(T,start+61,100.4,cum+100,99.8,100,.02,start+61);cum+=100;self.m.step(start+61)
        self.assertTrue(self.m.snapshot([T],start+61,True)[0])
        for j in (1,2):
            for sec in (10,25,40,55):
                t=start+60*j+sec;cum+=1000;p=100.4+j*.1+sec*.0005
                self.m.ingest(T,t,p,cum,99.8,100,.02,t);self.m.step(t)
        self.m.ingest(T,start+180,100.65,cum+1000,99.8,100,.02,start+180);self.m.step(start+180)
        rows=self.m.snapshot([T],start+180,True)[0];self.assertEqual(rows[0]['Stage'],'SOLID 5m CONFIRMED (TICK PROXY)')
    def test_no_future_or_weekend(self):
        start=ts('11:00','2026-12-26');self.m.ingest(T,start,100,100000,99.8,100,.02,start);self.assertEqual(self.m.states,{})
        start=ts('11:00');self.m.ingest(T,start+10,100,100000,99.8,100,.02,start);self.assertEqual(self.m.states,{})
    def test_no_signal_until_finished_minute(self):
        start=ts('09:15');inject(self.m,start,[100,100.1,100.2,100.3,100.4],vol=50000);self.m.step(start+59);self.assertEqual(self.m.snapshot([T],start+59,True)[0],[])
    def test_reset(self):
        self.assertTrue(do_signal(self.m,ts('09:15')));self.m.reset();self.assertEqual(self.m.states,{});self.assertEqual(self.m.snapshot([T],ts('09:16:01'),True)[0],[])
    def test_solid_symmetry(self):
        self.assertTrue(_solid(100,101,99.9,100.95,1));self.assertTrue(_solid(100,100.1,99,99.05,-1));self.assertFalse(_solid(100,101,99,100.1,1));self.assertFalse(_solid(100,101,99,99.9,-1))

class TestOpeningCompleted(unittest.TestCase):
    def frame(self,short=False,wick=False,history=5):
        frames=[]
        for day in pd.bdate_range('2026-12-16',periods=history):
            frames.append(pd.DataFrame([[100,100.2,99.8,100,40000]]*75,columns=COLS,index=pd.date_range(str(day.date())+' 09:15',periods=75,freq='5min',tz='Asia/Kolkata')))
        bar=[100,100.52,99.97,100.48,150000] if not wick else [100,101.5,99.5,100.2,150000]
        if short:bar=[200-bar[0],200-bar[2],200-bar[1],200-bar[3],bar[4]]
        frames.append(pd.DataFrame([bar],columns=COLS,index=pd.date_range('2026-12-24 09:15',periods=1,freq='5min',tz='Asia/Kolkata')))
        return pd.concat(frames)
    def test_first_completed_long_short(self):
        for side in [False,True]:
            row=latest_acceleration(self.frame(side),now='2026-12-24 09:20');self.assertIsNotNone(row);self.assertEqual(row['Direction'],'SHORT' if side else 'LONG');self.assertEqual(row['AccelerationPriority'],3);self.assertEqual(row['AccelerationSlotRVOL'],3.75)
    def test_wick_no(self):self.assertIsNone(latest_acceleration(self.frame(wick=True),now='2026-12-24 09:20'))
    def test_no_future(self):self.assertIsNone(latest_acceleration(self.frame(),now='2026-12-24 09:19:59'))
    def test_no_reference(self):self.assertIsNone(latest_acceleration(self.frame(history=4),now='2026-12-24 09:20'))
    def test_no_overnight_gap_only(self):
        df=self.frame();df.iloc[-1]=[105,105.1,104.98,105.02,150000];self.assertIsNone(latest_acceleration(df,now='2026-12-24 09:20'))
if __name__=='__main__':unittest.main(verbosity=2)
