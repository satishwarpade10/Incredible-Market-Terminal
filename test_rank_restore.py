"""Offline regression: subscriber factual ranking, correct candle/time and access."""
import ast
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase,main
from unittest.mock import Mock,patch
import pandas as pd
import numpy as np
from customer_view import project_market_ranking,MARKET_RANK_COLUMNS,cards_html
import scanner_engine

T=pd.Timestamp("2026-12-24 11:15",tz="Asia/Kolkata")
STAMP="24-Dec-2026 11:15 IST"
def row(s,o,c,stamp=STAMP,status="Latest completed candle",**extra):
    return {"Symbol":s,"Open":o,"Close":c,"Candle end (IST)":stamp,"Data status":status,**extra}

def extract(path,names,ns):
    nodes=[n for n in ast.parse(Path(__file__).with_name(path).read_text()).body if isinstance(n,(ast.FunctionDef,ast.ClassDef)) and n.name in names]
    exec(compile(ast.Module(body=nodes,type_ignores=[]),path,"exec"),ns)

class RankRestoreTests(TestCase):
    def test_full_rank_both_directions_and_secret_allowlist(self):
        df=pd.DataFrame([row("A.NS",100,101,TechnicalScore=999),row("B.NS",100,96,Private="SECRET"),row("C.NS",100,102)])
        v=project_market_ranking(df,boundary=str(T))
        self.assertEqual(list(v),list(MARKET_RANK_COLUMNS))
        self.assertEqual(v.Stock.tolist(),["B","C","A"])
        self.assertEqual(v.Rank.tolist(),[1,2,3])
        self.assertEqual(v["Candle move (%)"].tolist(),[-4,2,1])
        h=cards_html(v)
        self.assertIn("#1 · B",h);self.assertIn("▼ -4.00%",h);self.assertIn("▲ +2.00%",h)
        self.assertNotIn("SECRET",h+v.to_csv(index=False))
        self.assertNotIn("TechnicalScore",v.columns)
    def test_exclude_mismatch_stale_malformed_duplicate(self):
        df=pd.DataFrame([row("A.NS",100,105),row("A.NS",100,105),
            row("B.NS",100,110,"24-Dec-2026 11:00 IST"),row("C.NS",100,111,status="Older candle (stale)"),
            row("D.NS",0,100),row("E.NS",100,float("inf")),row("<script>",100,200)])
        v=project_market_ranking(df,boundary=str(T))
        self.assertEqual(v.Stock.tolist(),["A"])
        self.assertTrue(project_market_ranking(df,boundary="bad").empty)
        self.assertEqual(project_market_ranking(df,boundary=str(T),latest=False)["Data status"].tolist(),["Delayed / older data"])
    def test_worker_uses_completed_actual_candles_and_final_close(self):
        ns={"pd":pd,"np":np,"scanner_engine":scanner_engine,"IST":"Asia/Kolkata",
            "_fetch_paid_timeframe":Mock(),"_final_display_target":lambda target,tf:False,
            "_final_display_daily_closes":Mock(),"_selected_candle_move":lambda *a,**k:"+1.00 (+1.00%)"}
        extract("fin1.py",{"run_scheduled_market_rank"},ns)
        bars=pd.DataFrame({"Open":[100.0],"High":[104.0],"Low":[99.0],"Close":[103.0],"Volume":[1000]},index=pd.DatetimeIndex([T-pd.Timedelta(minutes=5)]))
        ns["_fetch_paid_timeframe"].return_value={"A.NS":bars.copy(),"B.NS":pd.DataFrame()}
        frame=ns["run_scheduled_market_rank"](("A.NS","B.NS"),"5m",T)
        self.assertEqual(frame.attrs["imt_missing_or_stale"],["B.NS"])
        self.assertEqual(frame.loc[0,"Close"],103)
        self.assertEqual(project_market_ranking(frame,boundary=str(T)).Stock.tolist(),["A"])
        # 15:15 -> 15:30 shortened final 30-minute candle, official close.
        end=pd.Timestamp("2026-12-24 15:30",tz=T.tz)
        bars.index=pd.DatetimeIndex([end-pd.Timedelta(minutes=15)])
        ns["_final_display_target"]=lambda *a:True
        ns["_final_display_daily_closes"].return_value={"A.NS":108.0}
        ns["_fetch_paid_timeframe"].return_value={"A.NS":bars.copy()}
        frame=ns["run_scheduled_market_rank"](("A.NS",),"30m",end+pd.Timedelta(minutes=30))
        self.assertEqual(frame.loc[0,"Close"],108)
        self.assertEqual(project_market_ranking(frame,boundary=str(end)).iloc[0]["Candle move (%)"],8)
    def test_scheduler_routes_factual_separate_from_model(self):
        from dataclasses import dataclass
        import time,hashlib,json
        ns={"dataclass":dataclass,"SCHEMA":"test","hashlib":hashlib,"json":json,"scanner_engine":scanner_engine,"time":time,"pd":pd,"LOG":Mock()}
        extract("market_data_service.py",{"Job","market_rank_job"},ns)
        scheduler=next(n for n in ast.parse(Path(__file__).with_name("market_data_service.py").read_text()).body if isinstance(n,ast.ClassDef) and n.name=="Scheduler")
        method=next(n for n in scheduler.body if isinstance(n,ast.FunctionDef) and n.name=="run_job")
        exec(compile(ast.Module(body=[method],type_ignores=[]),"scheduler","exec"),ns)
        job=ns["market_rank_job"](("A.NS","B.NS"),"5m")
        self.assertNotEqual(job.key,ns["Job"].make(("A.NS","B.NS"),"5m",source_tag="paid_fno_intraday").key)
        frame=pd.DataFrame([row("A.NS",100,101)])
        frame.attrs.update(imt_universe_size=2,imt_missing_or_stale=["B.NS"],imt_full_fresh_universe=False)
        fin=Mock();fin.run_scheduled_market_rank.return_value=frame
        store=Mock();store.get.return_value=None
        worker=SimpleNamespace(now=lambda:T,_daily_close_wait=lambda *a:False,_due=lambda *a:True,
            _is_daily_close=lambda *a:False,_tracks_outcome=lambda *a:True,daily_outcomes={},last_attempt={},fin=fin,store=store)
        ns["run_job"](worker,job)
        fin.run_scheduled_market_rank.assert_called_once_with(("A.NS","B.NS"),"5m",T)
        fin._scan_custom_universe_core.assert_not_called()
        store.put.assert_called_once()
    def test_subscriber_route_default_and_no_bypass(self):
        call=Mock();private=Mock();custom=Mock();st=Mock()
        st.toggle.return_value=False
        ns={"st":st,"_verified_live_research":lambda _:False,"_private_render_paid_fno_and_index_tab":private,
            "_render_subscription_gate":lambda **kw:True,"_render_ranked_fno_market":call,"render_objective_analytics":custom,
            "render_historical_tier_lab":Mock(),"INDEX_TICKERS":["^NSEI"],"DEFAULT_FNO_TICKERS":["A.NS"]}
        extract("fin1.py",{"render_paid_fno_and_index_tab"},ns)
        ns["render_paid_fno_and_index_tab"]()
        call.assert_called_once();custom.assert_not_called();private.assert_not_called()
        ns["_verified_live_research"]=lambda _:True
        ns["render_paid_fno_and_index_tab"]();private.assert_called_once()
        ns["_verified_live_research"]=lambda _:False
        ns["_render_subscription_gate"]=lambda **kw:False
        ns["render_paid_fno_and_index_tab"]();call.assert_called_once()
    def test_render_rank_entitled_only_and_timeframes(self):
        import sys
        service=Mock();job=SimpleNamespace(key="test")
        service.read.return_value={"frame":pd.DataFrame([row("A.NS",100,101)]),"boundary":str(T),"target":str(T)}
        mod=SimpleNamespace(get_service=lambda:service,market_rank_job=Mock(return_value=job))
        st=Mock();st.session_state={};st.radio.return_value="Intraday";st.selectbox.return_value="5m"
        st.fragment.side_effect=lambda **kw:lambda f:f
        render=Mock()
        ns={"st":st,"_paid_analytics_access":lambda _:False,"DEFAULT_FNO_TICKERS":["A.NS","B.NS"],"_scan_candle_label":lambda x:x,"_render_customer_cards":render}
        extract("fin1.py",{"_render_ranked_fno_market"},ns)
        with patch.dict(sys.modules,{"market_data_service":mod}):
            ns["_render_ranked_fno_market"]();service.request.assert_not_called()
            ns["_paid_analytics_access"]=lambda _:True
            ns["_render_ranked_fno_market"]()
            self.assertEqual(st.selectbox.call_args.args[1],["5m","10m","15m","30m"])
            mod.market_rank_job.assert_called_with(("A.NS","B.NS"),"5m");render.assert_called_once()
            st.radio.return_value="Positional";st.selectbox.return_value="1mo"
            ns["_render_ranked_fno_market"]()
            self.assertEqual(st.selectbox.call_args.args[1],["30m","1h","4h","1d","1w","1mo"])
            mod.market_rank_job.assert_called_with(("A.NS","B.NS"),"1mo")
if __name__=="__main__":main()
