"""Synthetic checks only; no real option signals or market data claimed."""
import unittest
import threading
import ast
import logging
from pathlib import Path
from typing import List, Optional
from datetime import date
from types import SimpleNamespace
from unittest.mock import Mock
from zoneinfo import ZoneInfo
import numpy as np
import pandas as pd
import premium_candle_rank as p
import nse_calendar as n
import scanner_engine
from option_momentum import Contract

T=lambda s:pd.Timestamp(s,tz="Asia/Kolkata")
END=T("2026-12-24 11:15");DAY=T("2026-12-24 15:30")
def contract(strike=1020,kind="CE",token="1",ticker="TEST.NS"):
    return Contract(ticker,token,f"{ticker[:-3]}28JAN27{strike}{kind}",date(2027,1,28),strike,kind,500)
def sample():
    idx=pd.DatetimeIndex([t for day in ["2026-12-21","2026-12-22","2026-12-23","2026-12-24"]
         for t in pd.date_range(T(day+" 09:15"),T(day+" 11:10"),freq="5min")])
    d=pd.DataFrame([[10,10.5,9.5,10.2,100]]*len(idx),index=idx,columns=p.COLS)
    d.loc[END-pd.Timedelta(minutes=5)]=[10,13.1,9.9,13,400]
    d.loc[END]=[13,99,12,98,90000]
    return d
def dates(target=DAY,periods=110,count=64):
    return pd.DatetimeIndex([x for x in pd.date_range(end=target.normalize(),periods=periods,freq='D') if n.session(x.date()) is not None][-count:])
def stock():
    idx=dates();rng=np.random.default_rng(9)
    c=100+np.cumsum(rng.normal(.35,.75,len(idx)))
    o=c-rng.normal(.25,.4,len(idx));h=np.maximum(o,c)+.5;l=np.minimum(o,c)-.5
    d=pd.DataFrame(dict(Open=o,High=h,Low=l,Close=c,Volume=500000),index=idx)
    x=max(d.High.iloc[-4:-1])+.1;d.iloc[-1]=[x,x+2.1,x-.1,x+2,900000];return d
def daily_option():
    d=pd.DataFrame([[10,10.5,9.5,10.2,100]]*12,index=dates(count=12),columns=p.COLS)
    d.iloc[-1]=[10,13.1,9.9,13,400]
    return d
def cash_frame(target,rows):
    d=pd.DataFrame(rows);d.attrs["imt_scheduler_boundary"]=str(target)
    return d
def row(ticker,close=1020,ok=True,direction="LONG",score=85,prev=None,prevday=None,session="2026-12-24"):
    return dict(Symbol=ticker,Session=session,Close=close,PreviousClose=prev,PreviousSession=prevday,
                CashOK=ok,Direction=direction,CashScore=score,TechnicalData=True)
SECTOR=dict(stock_bar=2.,sec_bar=.3,br_bar=.8,peers=5)

class PremiumTests(unittest.TestCase):
    def test_strike_selection_date_boundary(self):
        cs=[contract(1020,token="1"),contract(1050,token="2"),contract(980,"PE","3"),contract(950,"PE","4")]
        self.assertEqual(p.reference_contract(cs,1000,"CE",date(2026,12,15)).token,"2")
        self.assertEqual(p.reference_contract(cs,1000,"PE",date(2026,12,15)).token,"4")
        self.assertEqual(p.reference_contract(cs,1000,"CE",date(2026,12,16)).token,"1")
        self.assertEqual(p.reference_contract(cs,1000,"PE",date(2026,12,16)).token,"3")
        self.assertEqual(p.distance_for(date(2027,1,1)),.05)
        self.assertIsNone(p.reference_contract([contract(1020)],1000,"CE",date(2026,12,15)))
        self.assertIsNone(p.reference_contract(cs,0,"CE",date(2026,12,15)))

    def test_actual_premium_no_lookahead_and_no_weak_rows(self):
        r=p.observation(sample(),contract(),1000,"5m",END)
        self.assertIsNotNone(r)
        self.assertAlmostEqual(r["_premium_move"],30)
        cut=sample().drop(END)
        self.assertEqual(r,p.observation(cut,contract(),1000,"5m",END))
        self.assertIsNone(p.observation(cut.drop(END-pd.Timedelta(minutes=5)),contract(),1000,"5m",END))
        for invalid in ([10,13.1,9.9,10.1,400],[10,13.1,9.9,9.95,400],[10,13.1,9.9,13,100]):
            weak=cut.copy();weak.iloc[-1]=invalid
            self.assertIsNone(p.observation(weak,contract(),1000,"5m",END))

    def test_actual_daily_option(self):
        d=daily_option()
        self.assertIsNotNone(p.observation(d,contract(),1000,"1d",DAY))
        self.assertIsNone(p.observation(d.iloc[:-1],contract(),1000,"1d",DAY))
        weak=d.copy();weak.iloc[-1]=[10,13,9,10.3,400]
        self.assertIsNone(p.observation(weak,contract(),1000,"1d",DAY))

    def test_aggregation_exact_grid(self):
        d=sample();out=p.aggregate(d,"30m",END)
        self.assertEqual(out.index[-1],T("2026-12-24 10:45"))
        self.assertEqual(out.iloc[-1].Volume,900)
        self.assertEqual(out.iloc[-1].Close,13)
        missing=d.drop(T("2026-12-24 11:00"))
        self.assertIsNone(p.observation(missing,contract(),1000,"30m",END))
        self.assertEqual(p.aggregate(d,"1h",END).index[-1],T("2026-12-24 10:15"))

    def test_cash_technical_gate_and_true_prior_day(self):
        d=stock();r=p.cash_observation(d,"1d",DAY,SECTOR)
        self.assertTrue(r["CashOK"]);self.assertEqual(r["Direction"],"LONG")
        self.assertEqual(r["PreviousClose"],d.Close.iloc[-2])
        self.assertEqual(r["PreviousSession"],"2026-12-23")
        # A stock can have a strong green body yet fail relative volume or sector evidence.
        weak=d.copy();weak.iloc[-1,4]=100
        self.assertFalse(p.cash_observation(weak,"1d",DAY,SECTOR)["CashOK"])
        no_peers=p.cash_observation(d,"1d",DAY,None)
        self.assertTrue(no_peers["CashOK"])  # complete four-way evidence + breakout
        self.assertLess(no_peers["CashScore"],r["CashScore"])  # never invent peer strength
        self.assertFalse(p.cash_observation(d,"1d",DAY,dict(SECTOR,stock_bar=-1.))["CashOK"])
        missing=d.drop(d.index[-2])
        self.assertIsNone(p.cash_observation(missing,"1d",DAY,SECTOR)["PreviousClose"])
        # Future candle cannot influence a completed-candle test.
        future=d.copy();future.loc[T("2026-12-28")]=[100,999,99,998,9000000]
        self.assertEqual(r,p.cash_observation(future,"1d",DAY,SECTOR))

    def test_early_impulse_needs_real_directional_evidence(self):
        rng=np.random.default_rng(0);idx=dates()
        c=100+np.cumsum(rng.normal(-.06,.9,len(idx)))
        o=c-rng.normal(0,.4,len(idx));h=np.maximum(o,c)+.45;l=np.minimum(o,c)-.45
        d=pd.DataFrame(dict(Open=o,High=h,Low=l,Close=c,Volume=500000),index=idx)
        x=max(d.High.iloc[-4:-1])+.05;d.iloc[-1]=[x,x+1.8,x-.1,x+1.7,900000]
        self.assertTrue(p.cash_observation(d,"1d",DAY,SECTOR)["CashOK"])
        weak=d.copy();weak.iloc[-1,4]=100
        self.assertEqual(p.cash_observation(weak,"1d",DAY,SECTOR)["CashReason"],"activity")
        weak=d.copy();weak.iloc[-1,0]=weak.iloc[-1].Close-.01
        self.assertEqual(p.cash_observation(weak,"1d",DAY,SECTOR)["CashReason"],"body")
        stale=p.cash_observation(d.tail(5),"1d",DAY,SECTOR)
        self.assertFalse(stale["TechnicalData"])
        self.assertEqual(stale["CashReason"],"history")
        # A mirrored genuine downward impulse qualifies only in its own direction.
        bear=d.copy()
        bear[["Open","Close"]]=220-d[["Open","Close"]]
        bear["High"]=220-d.Low;bear["Low"]=220-d.High
        r=p.cash_observation(bear,"1d",DAY,dict(stock_bar=-2,sec_bar=-.3,br_bar=.2,peers=5))
        self.assertTrue(r["CashOK"]);self.assertEqual(r["Direction"],"SHORT")
        # The actual premium gate is unchanged, and weak premium never gets rank.
        premium=daily_option();premium.iloc[-1]=[10,13,9,10.2,400]
        self.assertIsNone(p.observation(premium,contract(),1000,"1d",DAY))

    def test_closed_session_review_and_fresh_live_boundary(self):
        weekend=T("2026-12-26 20:00")
        self.assertTrue(p._timely("5m",DAY,weekend))
        self.assertFalse(p._timely("5m",DAY,T("2026-12-24 15:31")))
        self.assertFalse(p._timely("5m",END,weekend))
        self.assertFalse(p._timely("5m",DAY,T("2026-12-28 09:16")))
        self.assertFalse(p._timely("5m",END,END+pd.Timedelta(minutes=3)))
        daily=cash_frame(DAY,[row("TEST.NS",prev=1000,prevday="2026-12-23")])
        pilot=SimpleNamespace(lock=threading.RLock(),day=DAY.date(),catalog={"TEST.NS":[contract()]})
        intraday=sample()
        intraday.index=intraday.index+pd.Timedelta(hours=4,minutes=15)
        # Exact 15:25 start and 15:30 end; the 15:30 row must not be used.
        self.assertIsNotNone(p.observation(intraday,contract(),1000,"5m",DAY))
        w=p.PremiumCandleWorker();w.request("5m")
        w.step(pilot,Mock(),["TEST.NS"],lambda tf:daily if tf in ("1d","5m") else None,
               lambda c,t,tf:daily_option() if tf=="1d" else intraday,threading.RLock(),weekend)
        self.assertEqual(w.snapshot("5m",["TEST.NS"],weekend)[1].Stock.tolist(),["TEST"])
        self.assertTrue(w.snapshot("5m",["TEST.NS"],T("2026-12-28 09:16"))[1].empty)

    def test_prior_close_exact_skip_holiday(self):
        d=cash_frame(DAY,[row("A.NS",close=100,prev=95,prevday="2026-12-23")])
        self.assertEqual(p.prior_close(d,"A.NS",T("2026-12-28 09:20")),100)
        self.assertEqual(p.prior_close(d,"A.NS",END),95)
        self.assertIsNone(p.prior_close(d,"A.NS",T("2026-12-29 09:20")))
        d.loc[0,"PreviousSession"]="2026-12-22"
        self.assertIsNone(p.prior_close(d,"A.NS",END))

    def test_worker_cash_and_premium_required_stock_only(self):
        # Weak cash never triggers an NFO call, and weak actual NFO never gets rank.
        daily=cash_frame(DAY,[row("GOOD.NS",close=1020,prev=1000,prevday="2026-12-23"),
                              row("WEAKCASH.NS",ok=False,prev=1000,prevday="2026-12-23"),
                              row("WEAKOPT.NS",prev=1000,prevday="2026-12-23"),
                              row("MISSING.NS",prev=None,prevday=None)])
        catalog={t:[contract(ticker=t,token=str(i),strike=1020),contract(ticker=t,token=str(10+i),strike=1050)] for i,t in enumerate(daily.Symbol,1)}
        pilot=SimpleNamespace(lock=threading.RLock(),day=DAY.date(),catalog=catalog)
        calls=[]
        def fetch(c,target,tf):
            calls.append((c.ticker,c.strike,target,tf))
            d=daily_option()
            if c.ticker=="WEAKOPT.NS":d.iloc[-1]=[10,13,9,10.4,400]
            return d
        w=p.PremiumCandleWorker();now=T("2026-12-26 15:00")
        w.step(pilot,Mock(),list(daily.Symbol),lambda tf:daily if tf=="1d" else None,fetch,threading.RLock(),now)
        self.assertEqual([a[0] for a in calls],["GOOD.NS","WEAKOPT.NS"])
        self.assertTrue(all(a[1]==1020 and a[2]==DAY and a[3]=="1d" for a in calls))
        _,frame,status=w.snapshot("1d",daily.Symbol,now)
        self.assertEqual(list(frame.columns),p.STOCK_COLUMNS)
        self.assertEqual(frame.Stock.tolist(),["GOOD"])
        self.assertEqual(status["anchor_missing"],1)
        self.assertEqual(status["checked"],2)
        self.assertEqual(status["cash_candidates"],2)
        self.assertTrue(w.snapshot("1d",daily.Symbol,T("2026-12-28 16:00"))[1].empty)

    def test_intraday_reference_from_prev_close_and_no_stale(self):
        now=END+pd.Timedelta(seconds=10);prev=n.previous_close(END.date())
        daily=cash_frame(prev,[row("TEST.NS",close=1000,session=str(prev.date()))])
        current=cash_frame(END,[row("TEST.NS",close=1040)])
        pilot=SimpleNamespace(lock=threading.RLock(),day=END.date(),catalog={"TEST.NS":[contract(),contract(1060,token="2")]})
        calls=[]
        def fetch(c,target,tf):calls.append((c.token,target,tf));return sample()
        w=p.PremiumCandleWorker()
        w.step(pilot,Mock(),["TEST.NS"],lambda tf:daily if tf=="1d" else current if tf=="5m" else None,fetch,threading.RLock(),now)
        self.assertEqual(calls,[("1",END,"5m")])
        self.assertEqual(w.snapshot("5m",["TEST.NS"],now)[1].Stock.tolist(),["TEST"])
        self.assertTrue(w.snapshot("5m",["TEST.NS"],END+pd.Timedelta(minutes=3))[1].empty)

    def test_live_audit_records_only_actual_rank_once_and_never_closed(self):
        import json
        now=END+pd.Timedelta(seconds=10);prev=n.previous_close(END.date())
        daily=cash_frame(prev,[row("TEST.NS",close=1000,session=str(prev.date()))])
        current=cash_frame(END,[row("TEST.NS",close=1040)])
        pilot=SimpleNamespace(lock=threading.RLock(),day=END.date(),catalog={"TEST.NS":[contract()]})
        w=p.PremiumCandleWorker()
        args=(pilot,Mock(),["TEST.NS"],lambda tf:daily if tf=="1d" else current if tf=="5m" else None,Mock(return_value=sample()),threading.RLock())
        with self.assertLogs("imt.premium_candles",level="WARNING") as logs:
            w.step(*args,now)
            w.step(*args,now+pd.Timedelta(seconds=1))
        reports=[json.loads(x.split("IMT_LIVE_RANK_AUDIT ",1)[1]) for x in logs.output if "IMT_LIVE_RANK_AUDIT " in x]
        self.assertEqual(len(reports),2)
        self.assertEqual(reports[0]["rows"],[])
        self.assertEqual(reports[1]["rows"][0]["first_seen"],str(now))
        self.assertEqual(reports[1]["rows"][0]["premium_close"],13)
        self.assertEqual(reports[1]["rows"][0]["cash_close"],1040)
        self.assertEqual(reports[1]["rows"][0]["expiry"],"2027-01-28")
        self.assertEqual(reports[1]["checked"],{"TEST.NS":"qualified"})
        self.assertEqual(w.snapshot("5m",["TEST.NS"],now)[1].columns.tolist(),p.STOCK_COLUMNS)

    def test_budget_and_pending_never_rank_unchecked_contracts(self):
        names=[f"S{i}.NS" for i in range(11)]
        daily=cash_frame(DAY,[row(t,prev=1000,prevday="2026-12-23") for t in names])
        pilot=SimpleNamespace(lock=threading.RLock(),day=DAY.date(),catalog={t:[contract(ticker=t,token=str(i+1))] for i,t in enumerate(names)})
        fetch=Mock(return_value=daily_option());w=p.PremiumCandleWorker()
        now=T("2026-12-26 15:00")
        args=(pilot,Mock(),names,lambda tf:daily if tf=="1d" else None,fetch,threading.RLock())
        w.step(*args,now)
        self.assertEqual(fetch.call_count,8)
        _,frame,status=w.snapshot("1d",names,now)
        self.assertEqual(len(frame),8);self.assertEqual(status["pending"],3)
        w.step(*args,now+pd.Timedelta(minutes=5))
        self.assertEqual(fetch.call_count,11)
        self.assertEqual(len(w.snapshot("1d",names,now+pd.Timedelta(minutes=5))[1]),11)

    def test_review_recovers_after_two_provider_failures_without_restart(self):
        daily=cash_frame(DAY,[row("TEST.NS",prev=1000,prevday="2026-12-23")])
        pilot=SimpleNamespace(lock=threading.RLock(),day=DAY.date(),catalog={"TEST.NS":[contract()]})
        fetch=Mock(side_effect=[None,None,daily_option()])
        w=p.PremiumCandleWorker();now=T("2026-12-26 15:00")
        args=(pilot,Mock(),["TEST.NS"],lambda tf:daily if tf=="1d" else None,fetch,threading.RLock())
        w.step(*args,now)
        self.assertEqual(w.snapshot("1d",daily.Symbol,now)[2]["pending"],1)
        w.step(*args,now+pd.Timedelta(minutes=1));self.assertEqual(fetch.call_count,1)
        w.step(*args,now+pd.Timedelta(minutes=5))
        self.assertEqual(w.snapshot("1d",daily.Symbol,now)[2]["unavailable"],1)
        self.assertTrue(w.snapshot("1d",daily.Symbol,now)[1].empty)
        w.step(*args,now+pd.Timedelta(minutes=19));self.assertEqual(fetch.call_count,2)
        w.step(*args,now+pd.Timedelta(minutes=20))
        self.assertEqual(fetch.call_count,3)
        self.assertEqual(w.snapshot("1d",daily.Symbol,now)[1].Stock.tolist(),["TEST"])
        self.assertEqual(w.snapshot("1d",daily.Symbol,now)[2]["unavailable"],0)
        w.step(*args,now+pd.Timedelta(minutes=40));self.assertEqual(fetch.call_count,3)

    def test_live_retries_once_within_completed_candle_window(self):
        now=END+pd.Timedelta(seconds=5);prev=n.previous_close(END.date())
        daily=cash_frame(prev,[row("TEST.NS",close=1000,session=str(prev.date()))])
        current=cash_frame(END,[row("TEST.NS",close=1040)])
        pilot=SimpleNamespace(lock=threading.RLock(),day=END.date(),catalog={"TEST.NS":[contract()]})
        fetch=Mock(side_effect=[None,sample()])
        w=p.PremiumCandleWorker();args=(pilot,Mock(),["TEST.NS"],lambda tf:daily if tf=="1d" else current if tf=="5m" else None,fetch,threading.RLock())
        w.step(*args,now)
        w.step(*args,now+pd.Timedelta(seconds=30));self.assertEqual(fetch.call_count,1)
        w.step(*args,now+pd.Timedelta(seconds=45));self.assertEqual(fetch.call_count,2)
        self.assertEqual(w.snapshot("5m",daily.Symbol,now+pd.Timedelta(seconds=45))[1].Stock.tolist(),["TEST"])
        self.assertTrue(w.snapshot("5m",daily.Symbol,END+pd.Timedelta(seconds=151))[1].empty)

    def test_exact_bar_insufficient_history_stays_unranked_and_not_refetched(self):
        daily=cash_frame(DAY,[row("TEST.NS",prev=1000,prevday="2026-12-23")])
        pilot=SimpleNamespace(lock=threading.RLock(),day=DAY.date(),catalog={"TEST.NS":[contract()]})
        fetch=Mock(return_value=daily_option().tail(2));w=p.PremiumCandleWorker()
        now=T("2026-12-26 15:00");args=(pilot,Mock(),["TEST.NS"],lambda tf:daily if tf=="1d" else None,fetch,threading.RLock())
        w.step(*args,now);w.step(*args,now+pd.Timedelta(hours=2))
        self.assertEqual(fetch.call_count,1)
        self.assertEqual(w.snapshot("1d",daily.Symbol,now)[2]["unavailable"],1)
        self.assertTrue(w.snapshot("1d",daily.Symbol,now)[1].empty)

    def test_missing_reference_contract_is_not_provider_failure(self):
        daily=cash_frame(DAY,[row("TEST.NS",prev=1000,prevday="2026-12-23"),row("OTHER.NS",ok=False)])
        pilot=SimpleNamespace(lock=threading.RLock(),day=DAY.date(),catalog={"OTHER.NS":[contract(ticker="OTHER.NS")]})
        fetch=Mock();w=p.PremiumCandleWorker();now=T("2026-12-27 11:45")
        w.step(pilot,Mock(),list(daily.Symbol),lambda tf:daily if tf=="1d" else None,fetch,threading.RLock(),now)
        _,r,status=w.snapshot("1d",daily.Symbol,now)
        self.assertTrue(r.empty);self.assertEqual(status["no_contract"],1)
        self.assertEqual(status["unavailable"],0);fetch.assert_not_called()

    def test_nfo_provider_uses_token_and_interval(self):
        tree=ast.parse(Path(__file__).with_name("angel_data.py").read_text())
        funcs=[x for x in tree.body if isinstance(x,ast.FunctionDef) and x.name in ("fetch_option_reference_candles","_to_frame")]
        candle=Mock()
        ns={"pd":pd,"List":List,"Optional":Optional,"IST":ZoneInfo("Asia/Kolkata"),"log":logging.getLogger(__name__),"scanner_engine":scanner_engine,
            "is_enabled":lambda:True,"history_enabled":lambda:True,"history_quota_wait":lambda:0,"_candles":candle}
        exec(compile(ast.Module(body=funcs,type_ignores=[]),"angel_data.py","exec"),ns)
        for tf,d,t,interval in [("5m",sample(),END,"FIVE_MINUTE"),("1d",daily_option(),DAY,"ONE_DAY")]:
            candle.return_value=[[i.isoformat(),*r] for i,r in d.iterrows()]
            frame=ns["fetch_option_reference_candles"](contract(),t,tf)
            self.assertEqual(candle.call_args.args[:3],("NFO","1",interval))
            self.assertEqual(frame.iloc[-1].Close,13)
        ns["is_enabled"]=lambda:False;candle.reset_mock()
        self.assertIsNone(ns["fetch_option_reference_candles"](contract(),END));candle.assert_not_called()

    def test_cross_module_ranking_checks_own_entitlement_and_filters_universe(self):
        from unittest.mock import patch
        import market_data_service as svc
        from zoneinfo import ZoneInfo
        tree=ast.parse(Path(__file__).with_name("fin1.py").read_text())
        fn=next(x for x in tree.body if isinstance(x,ast.FunctionDef) and x.name=="_render_premium_reference_ranking")
        st=Mock()
        st.session_state={}
        st.fragment.side_effect=lambda **kwargs: (lambda f:f)
        allowed={"swing":True,"investment":False,"fno_index":False}
        access=Mock(side_effect=lambda module: allowed[module])
        ns={"st":st,"_verified_live_research":access,"DEFAULT_FNO_TICKERS":["A.NS","B.NS"],"pd":pd,
            "IST":ZoneInfo("Asia/Kolkata"),"_scan_candle_label":str}
        exec(compile(ast.Module(body=[fn],type_ignores=[]),"premium_ui","exec"),ns)
        view=ns["_render_premium_reference_ranking"]
        service=Mock()
        service.store.get.return_value=None
        ns["_render_customer_cards"]=Mock()
        with patch.object(svc,"get_service",return_value=service),patch.object(p.PREMIUM_CANDLES,"request") as req,patch.object(p.PREMIUM_CANDLES,"snapshot",return_value=(DAY,p.rank_view([]),None)) as snap:
            view(("A.NS","NONFNO.NS"),"1d",module_key="investment")
            req.assert_not_called()
            snap.assert_not_called()
            view(("A.NS","NONFNO.NS","A.NS"),"1d",module_key="swing")
            self.assertEqual(snap.call_args.args[:2],("1d",("A.NS",)))
            self.assertTrue(all(c.args==("swing",) for c in access.call_args_list[1:]))
            req.reset_mock();snap.reset_mock()
            view(("A.NS",),"1w",module_key="swing")
            req.assert_not_called();snap.assert_not_called()
            view(("NONFNO.NS",),"1d",module_key="swing")
            req.assert_not_called();snap.assert_not_called()
            # Approved customers get stock-ranked cards with only factual stock market fields.
            ns["_verified_private_admin"]=lambda:False
            visible=pd.DataFrame([[1,"A","LONG","1d"]],columns=p.STOCK_COLUMNS)
            status=dict(technical_covered=2,checked=1,cash_candidates=1,unavailable=0,pending=0,anchor_missing=0)
            snap.return_value=(DAY,visible,status)
            view(("A.NS",),"1d",module_key="swing")
            from customer_view import PUBLIC_COLUMNS
            cards=ns["_render_customer_cards"].call_args.args[0]
            self.assertEqual(list(cards),list(PUBLIC_COLUMNS))
            self.assertEqual(cards.Stock.tolist(),["A"])
            self.assertEqual(cards.Rank.tolist(),[1])
            self.assertTrue(cards["Close (₹)"].isna().all())
            st.dataframe.assert_not_called()
            snap.reset_mock()
            # Loss of entitlement before the fragment executes never reveals the results.
            access.side_effect=[True,False]
            view(("A.NS",),"1d",module_key="swing")
            snap.assert_not_called();st.rerun.assert_called()

    def test_all_paid_modules_remain_auth_gated_and_use_stock_research(self):
        tree=ast.parse(Path(__file__).with_name("fin1.py").read_text())
        defs={n.name:ast.unparse(n) for n in tree.body if isinstance(n,ast.FunctionDef)}
        for suffix,mod in (("fno_and_index","fno_index"),("swing_trading","swing"),("investment","investment")):
            public=defs[f"render_paid_{suffix}_tab"]
            private=defs[f"_private_render_paid_{suffix}_tab"]
            self.assertIn(f"_verified_live_research('{mod}')",public)
            self.assertIn("Premium Momentum research is not enabled for this account",public)
            self.assertNotIn("_render_premium_reference_ranking",private)
            self.assertIn(f"_verified_live_research('{mod}')",private)
        self.assertIn("_render_stock_candle_ranking",defs["_private_render_paid_fno_and_index_tab"])
        self.assertIn("_render_scan_table",defs["_private_render_paid_swing_trading_tab"])
        self.assertIn("_render_scan_table",defs["_private_render_paid_investment_tab"])
        self.assertNotIn("_render_premium_reference_ranking",defs["_private_render_daily_scanner_tab"])
        self.assertIn("_verified_private_admin()",defs["_private_render_daily_scanner_tab"])

if __name__=="__main__":unittest.main()

