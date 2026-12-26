"""Synthetic and partial previously supplied chart checks, no real profit claim."""
import ast
from pathlib import Path
from unittest import TestCase,main
import pandas as pd
import numpy as np
import forward_momentum as fm
import scanner_engine as se
from customer_view import project_shortlist
TZ="Asia/Kolkata"
COLS=fm.COLS
def bars(idx,o=100):
    return pd.DataFrame([[o,o+.5,o-.1,o+.45,100000]]*len(idx),columns=COLS,index=idx)
def trading_sessions(n=14):
    ds=pd.bdate_range("2026-11-30",periods=n,tz=TZ)
    return pd.concat([bars(pd.date_range(d+pd.Timedelta(hours=9,minutes=15),periods=75,freq="5min")) for d in ds])
def series_daily(n=100):
    ix=pd.bdate_range("2026-07-01",periods=n,tz=TZ)
    return bars(ix)
class HorizonTests(TestCase):
    def test_windows_all_timeframes(self):
        for tf,(lo,hi,_) in fm.HORIZONS.items():
            if tf=="4h":
                idx=pd.DatetimeIndex([pd.Timestamp("2026-12-23 09:15",tz=TZ),pd.Timestamp("2026-12-23 13:15",tz=TZ)])
            elif tf in fm.MINUTES:
                idx=pd.date_range("2026-12-23 09:15",periods=hi+2,freq=f"{fm.MINUTES[tf]}min",tz=TZ)
            else:idx=pd.date_range("2026-01-05",periods=2,freq={"1d":"B","1w":"W-MON","1mo":"MS"}[tf],tz=TZ)
            self.assertEqual(fm._window(idx,0,tf),(1,hi+1,lo),tf)
            self.assertIsNone(fm._window(idx[:1],0,tf))
    def test_no_padding_or_overnight_intraday(self):
        ix=pd.date_range("2026-12-23 15:00",periods=6,freq="5min",tz=TZ)
        self.assertEqual(fm._window(ix,0,"5m"),(1,6,4)) # 25 minutes available
        self.assertIsNone(fm._window(ix[:5],0,"5m"))
        self.assertIsNone(fm._window(ix,2,"5m")) # only 15 minutes left
        ix=pd.date_range("2026-12-23 11:00",periods=7,freq="5min",tz=TZ)
        self.assertIsNone(fm._window(ix.delete(3),0,"5m"))
        self.assertIsNone(fm._window(ix[:5],0,"5m"))
        ix=pd.DatetimeIndex([pd.Timestamp("2026-12-23 14:45",tz=TZ),pd.Timestamp("2026-12-23 15:15",tz=TZ)])
        self.assertIsNone(fm._window(ix,0,"30m")) # next bucket only 15m
    def test_entry_next_open_and_stop_wins(self):
        ix=pd.date_range("2026-12-23 11:00",periods=7,freq="5min",tz=TZ)
        d=bars(ix);d.iloc[0,:4]=[90,101,89,100]
        d.iloc[1:,:4]=[105,106.5,104.95,106]
        r=fm._outcome(d,0,"5m",1,1,.5)
        self.assertEqual(r["entry"],105)
        self.assertTrue(r["follow_through"])
        d.iloc[1,:4]=[105,106.5,104,106]
        r=fm._outcome(d,0,"5m",1,1,.5)
        self.assertFalse(r["target_first"]);self.assertEqual(r["reason"],"Adverse first")
    def test_transient_wick_not_followthrough(self):
        ix=pd.date_range("2026-12-23 11:00",periods=7,freq="5min",tz=TZ);d=bars(ix)
        d.iloc[1,:4]=[100,102,99.9,101]
        d.iloc[2:,:4]=[100,100.1,99.9,100]
        r=fm._outcome(d,0,"5m",1,1,.5)
        self.assertTrue(r["target_first"]);self.assertFalse(r["follow_through"])
    def test_short_and_periodic(self):
        d=series_daily(2);d.iloc[1,:4]=[100,100.1,97,97.5]
        r=fm._outcome(d,0,"1d",-1,2,1)
        self.assertTrue(r["follow_through"]);self.assertAlmostEqual(r["mfe_pct"],3)
    def test_no_future_observation(self):
        d=trading_sessions()
        t=d.index[-10]+pd.Timedelta(minutes=5)
        a=se.forward_observation(d,"5m",t,"LONG")
        b=se.forward_observation(d.loc[:d.index[-10]],"5m",t,"LONG")
        self.assertIsNotNone(a);self.assertEqual(a,b)
        self.assertGreaterEqual(a["ForwardTargetMovePct"],.60)
        self.assertIsNone(se.forward_observation(d,"5m",t+pd.Timedelta(days=3),"LONG"))
    def test_analogs_matured_and_minimum(self):
        d=trading_sessions();short=d.iloc[:75*3+20]
        r=fm.observe(short,"5m",1)
        self.assertIsNotNone(r);self.assertIsNone(r["ForwardAnalogFollowPct"])
        # 14 sessions with identical valid directional shapes, prior same-slot volume.
        r=fm.observe(d.iloc[:75*13+40],"5m",1)
        self.assertGreaterEqual(r["ForwardAnalogCount"],fm.MIN_ANALOGS)
        self.assertIsNotNone(r["ForwardAnalogFollowPct"])
    def test_forward_rank_preserves_watch_and_first_candle(self):
        f=pd.DataFrame([dict(Ticker="A",Timeframe="5m",TechnicalScore=90,CombinedRankScore=90,ForwardEvidenceScore=15,PremiumTier=3),
                        dict(Ticker="B",Timeframe="5m",TechnicalScore=80,CombinedRankScore=80,ForwardEvidenceScore=95,PremiumTier=1),
                        dict(Ticker="C",Timeframe="5m",TechnicalScore=70,CombinedRankScore=70,ForwardEvidenceScore=60,AccelerationPriority=2),
                        dict(Ticker="WATCH",Timeframe="5m",TechnicalScore=100,CombinedRankScore=100,ForwardEvidenceScore=100,AccelerationPriority=1,WatchOnly=1),
                        dict(Ticker="LATE",Timeframe="5m",TechnicalScore=99,CombinedRankScore=99,ForwardHorizonStatus="Insufficient session time",AccelerationPriority=2)])
        r=fm.rank_forward(f,"5m")
        self.assertEqual(r.Ticker.tolist()[:3],["C","B","A"])
        self.assertEqual(set(r.Ticker.iloc[-2:]),{"WATCH","LATE"})
        self.assertEqual(r.QualityRank.tolist(),list(range(1,6)))
        self.assertNotIn("ForwardRankScore",project_shortlist(r).columns)
        r["MarketDataStatus"]="LATEST AVAILABLE (NOT EXCHANGE-GUARANTEED LIVE)"
        r["SignalCandleTimeIST"]="24-Dec-2026 15:15 IST"
        public=project_shortlist(r)
        self.assertIn("time window too short",public.loc[public.Stock.eq("LATE"),"Observation"].iloc[0])
        self.assertEqual(set(f.Ticker),set(r.Ticker))
    def test_partial_real_chart_no_fabricated_30min(self):
        from replay_test import frame
        d=frame()
        t=pd.Timestamp("2026-12-24 11:10",tz=TZ) # signal closes at 11:15
        # 24-Dec chart ends at 11:35 bar open: cannot measure full 30 min to 11:45.
        i=d.index.get_loc(t)
        self.assertIsNone(fm._window(d.index,i,"5m"))
        r=fm.observe(d.iloc[:i+1],"5m",1)
        self.assertIsNotNone(r);self.assertIsNone(r["ForwardAnalogFollowPct"])
    def test_integration_order_and_gating(self):
        source=Path(__file__).with_name("fin1.py").read_text()
        core=next(n for n in ast.parse(source).body if isinstance(n,ast.FunctionDef) and n.name=="_scan_custom_universe_core")
        x=ast.get_source_segment(source,core)
        self.assertLess(x.index("scanner_engine.evaluate"),x.index("scanner_engine.forward_observation"))
        self.assertLess(x.index("rank_with_institutional_context"),x.index("rank_forward_candidates"))
        self.assertIn("if quant_enabled:",x)
if __name__=="__main__":main()
