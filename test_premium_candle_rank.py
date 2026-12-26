import unittest
import threading
from datetime import date
from types import SimpleNamespace
from unittest.mock import Mock
import pandas as pd
import premium_candle_rank as p
from option_momentum import Contract
import ast
import logging
from pathlib import Path
from typing import List, Optional
import scanner_engine
from zoneinfo import ZoneInfo

T=lambda s:pd.Timestamp(s,tz="Asia/Kolkata")
END=T("2026-12-24 11:15")
def contract(strike=1020,kind="CE",token="1",ticker="TEST.NS"):
    return Contract(ticker,token,f"{ticker[:-3]}28JAN27{strike}{kind}",date(2027,1,28),strike,kind,500)

def sample():
    idx=pd.DatetimeIndex([t for day in ["2026-12-21","2026-12-22","2026-12-23","2026-12-24"]
         for t in pd.date_range(T(day+" 09:15"),T(day+" 11:10"),freq="5min")])
    d=pd.DataFrame([[10,10.5,9.5,10.2,100]]*len(idx),index=idx,columns=p.COLS)
    d.loc[END-pd.Timedelta(minutes=5)]=[10,13.1,9.9,13,400]
    d.loc[END]=[13,99,12,98,90000] # still forming, exclude
    return d

class PremiumTests(unittest.TestCase):
    def test_strike_selection(self):
        cs=[contract(1010,token="2"),contract(1020),contract(1030,token="3"),
            contract(980,"PE","4"),contract(960,"PE","5")]
        self.assertEqual(p.reference_contract(cs,1000,"CE").token,"1")
        self.assertEqual(p.reference_contract(cs,1000,"PE").token,"4")
        self.assertIsNone(p.reference_contract([contract(1050)],1000,"CE"))
        self.assertIsNone(p.reference_contract(cs,0,"CE"))

    def test_actual_premium_only_and_no_lookahead(self):
        r=p.observation(sample(),contract(),1000,"5m",END)
        self.assertIsNotNone(r)
        self.assertEqual(r["Close (₹)"],13)
        self.assertEqual(r["Premium move (%)"],30)
        self.assertEqual(r["_rvol"],4)
        self.assertTrue(r["_solid"])
        self.assertTrue(r["_horizon"])
        cut=sample().drop(END)
        self.assertEqual(r,p.observation(cut,contract(),1000,"5m",END))
        self.assertIsNone(p.observation(cut.drop(END-pd.Timedelta(minutes=5)),contract(),1000,"5m",END))

    def test_aggregation_exact_grid(self):
        d=sample()
        out=p.aggregate(d,"30m",END)
        self.assertEqual(out.index[-1],T("2026-12-24 10:45"))
        self.assertEqual(out.iloc[-1].Volume,900)
        self.assertEqual(out.iloc[-1].Close,13)
        missing=d.drop(T("2026-12-24 11:00"))
        self.assertIsNone(p.observation(missing,contract(),1000,"30m",END))
        self.assertEqual(p.aggregate(d,"1h",END).index[-1],T("2026-12-24 10:15"))
        self.assertEqual(p.aggregate(d,"10m",END).index[-1],T("2026-12-24 11:05"))

    def test_rank_stock_projection_and_dedup(self):
        r=p.observation(sample(),contract(),1000,"5m",END)
        weaker=dict(r,Option="TEST28JAN27980PE",_score=r["_score"]-1)
        other=dict(r,Stock="SECOND",Option="SECOND28JAN27980PE",_solid=False,_score=100)
        ranked=p.rank_view([weaker,r,other])
        self.assertEqual(list(ranked.columns),p.STOCK_COLUMNS)
        self.assertEqual(ranked.Stock.tolist(),["TEST","SECOND"])
        self.assertEqual(ranked.Direction.tolist(),["LONG","SHORT"])
        self.assertEqual(ranked.Observation.tolist(),["Momentum","Review only"])
        self.assertEqual(ranked.Rank.tolist(),[1,2])

    def test_worker_anchor_fixed_and_stale_rejected(self):
        start=int((END-pd.Timedelta(minutes=5)).timestamp())
        bar=SimpleNamespace(start=start,covered=True,first=start+2,o=1000)
        monitor=SimpleNamespace(lock=threading.RLock(),allowed={"TEST.NS"},
            states={"TEST.NS":SimpleNamespace(bars=[bar])},
            option_inputs=lambda _:([("TEST.NS",1040)],[]))
        pilot=SimpleNamespace(lock=threading.RLock(),day=END.date(),
            catalog={"TEST.NS":[contract(),contract(1060,token="2")]})
        calls=[]
        def fetch(c,t):calls.append((c.token,t));return sample()
        w=p.PremiumCandleWorker()
        w.step(pilot,monitor,fetch,threading.RLock(),END+pd.Timedelta(seconds=10))
        self.assertEqual(calls,[("1",END)])
        self.assertEqual(w.snapshot("5m",["TEST.NS"],END)[1].Stock.tolist(),["TEST"])
        self.assertTrue(w.snapshot("5m",["TEST.NS"],END+pd.Timedelta(minutes=5))[1].empty)
        w.step(pilot,monitor,fetch,threading.RLock(),END+pd.Timedelta(seconds=20))
        self.assertEqual(len(calls),1)
        bar.first=start+30
        w2=p.PremiumCandleWorker()
        w2.step(pilot,monitor,fetch,threading.RLock(),END+pd.Timedelta(seconds=10))
        self.assertTrue(w2.snapshot("5m",["TEST.NS"],END)[1].empty)

    def test_nfo_provider_uses_real_token_and_completed_bars(self):
        records=[[i.isoformat(),*r] for i,r in sample().iterrows()]
        # Exercise the exact production functions without contacting the broker
        # or importing its optional network client in the unit environment.
        tree=ast.parse(Path(__file__).with_name("angel_data.py").read_text())
        funcs=[x for x in tree.body if isinstance(x,ast.FunctionDef) and x.name in
               ("fetch_option_reference_candles","_to_frame")]
        candle=Mock(return_value=records)
        ns={"pd":pd,"List":List,"Optional":Optional,"IST":ZoneInfo("Asia/Kolkata"),
            "log":logging.getLogger(__name__),"scanner_engine":scanner_engine,
            "is_enabled":lambda:True,"history_quota_wait":lambda:0,"_candles":candle}
        exec(compile(ast.Module(body=funcs,type_ignores=[]),"angel_data.py","exec"),ns)
        frame=ns["fetch_option_reference_candles"](contract(),END)
        self.assertEqual(candle.call_args.args[:3],("NFO","1","FIVE_MINUTE"))
        self.assertEqual(frame.index[-1],END-pd.Timedelta(minutes=5))
        self.assertEqual(frame.iloc[-1].Close,13)
        ns["is_enabled"]=lambda:False
        candle.reset_mock()
        self.assertIsNone(ns["fetch_option_reference_candles"](contract(),END))
        candle.assert_not_called()

if __name__=="__main__":unittest.main()
