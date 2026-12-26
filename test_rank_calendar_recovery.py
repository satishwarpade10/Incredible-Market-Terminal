"""Regression for Christmas weekend blank subscriber rankings; synthetic OHLC only."""
import ast
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase,main
from unittest.mock import Mock
import tempfile
import pandas as pd
import numpy as np
import nse_calendar as nse
import scanner_engine as se
import forward_momentum as fm
import market_data_service as svc
from market_cache import ResultStore
from customer_view import project_market_ranking

def t(x):return pd.Timestamp(x,tz="Asia/Kolkata")
def make_bars(labels):
    return pd.DataFrame({"Open":100.,"High":105.,"Low":95.,"Close":103.,"Volume":1000.},index=pd.DatetimeIndex([t(x) for x in labels]))
def funcs(names,ns):
    root=ast.parse(Path(__file__).with_name("fin1.py").read_text())
    nodes=[x for x in root.body if isinstance(x,ast.FunctionDef) and x.name in names]
    exec(compile(ast.Module(body=nodes,type_ignores=[]),"fin1.py","exec"),ns)

class WeekendRank(TestCase):
    def test_holiday_weekend_all_completed_timeframes(self):
        for now in ("2026-12-25 10:00","2026-12-26 14:30","2026-12-27 20:00","2026-12-28 09:15:30"):
            for tf in (*se.INTRADAY_TFS,"1d","1w"):
                self.assertEqual(se.expected_completed_end(tf,t(now)),t("2026-12-24 15:30"))
            self.assertEqual(se.expected_completed_end("1mo",t(now)),t("2026-11-30 15:30"))
        self.assertEqual(se.expected_completed_end("5m",t("2026-12-28 09:20")),t("2026-12-28 09:20"))
        self.assertEqual(se.expected_completed_end("30m",t("2026-12-24 15:30")),t("2026-12-24 15:30"))
    def test_holiday_rows_invalid_and_next_session(self):
        idx=make_bars(["2026-12-24","2026-12-25","2026-12-26"]).index
        self.assertEqual(se.candle_end_times(idx,"1d").notna().tolist(),[True,False,False])
        self.assertEqual(len(se.completed_bars(make_bars(["2026-12-24","2026-12-25"]),"1d",t("2026-12-26 14:30"))),1)
        self.assertEqual(fm._window(make_bars(["2026-12-24","2026-12-28"]).index,0,"1d"),(1,2,1))
        self.assertIsNone(fm._window(make_bars(["2026-12-24","2026-12-29"]).index,0,"1d"))
    def test_factual_rank_saved_and_displayed_on_weekend(self):
        fin=Mock()
        fin.DEFAULT_FNO_TICKERS=["A.NS","B.NS"];fin.INVESTMENT_CANDIDATE_TICKERS=["A.NS"]
        fin.INDEX_TICKERS=["^NSEI"];fin.SWING_CANDIDATE_TICKERS=["A.NS"]
        fin.PAID_FNO_PERIODS={tf:"1y" for tf in svc.TF_ORDER}
        ns={"pd":pd,"np":np,"scanner_engine":se,"nse":nse,"IST":"Asia/Kolkata",
            "_fetch_paid_timeframe":Mock(return_value={"A.NS":make_bars(["2026-12-24"]),"B.NS":make_bars(["2026-12-23"])}),
            "_final_display_daily_closes":Mock(),"logging":Mock()}
        funcs({"run_scheduled_market_rank","_selected_candle_move","_final_display_target"},ns)
        fin.run_scheduled_market_rank=ns["run_scheduled_market_rank"]
        current=t("2026-12-26 14:30")
        with tempfile.TemporaryDirectory() as d:
            worker=svc.Scheduler(fin,store=ResultStore(d+"/results.sqlite3"),now=lambda:current)
            job=svc.market_rank_job(fin.DEFAULT_FNO_TICKERS,"1d")
            self.assertIn(job.key,worker.defaults)
            worker.run_job(job)
            view=worker.read(job)
            self.assertEqual(view["boundary"],str(t("2026-12-24 15:30")))
            rank=project_market_ranking(view["frame"],boundary=view["boundary"],latest=True)
            self.assertEqual(rank.Stock.tolist(),["A"])
            self.assertEqual(rank["Candle move (%)"].tolist(),[3])
            self.assertEqual(view["frame"].attrs["imt_missing_or_stale"],["B.NS"])
            worker.store.db.close()
    def test_no_data_is_not_a_shortlist(self):
        fin=Mock()
        fin.DEFAULT_FNO_TICKERS=["A.NS"];fin.INVESTMENT_CANDIDATE_TICKERS=["B.NS"]
        fin.INDEX_TICKERS=["^NSEI"];fin.SWING_CANDIDATE_TICKERS=["A.NS"]
        fin.PAID_FNO_PERIODS={tf:"1y" for tf in svc.TF_ORDER}
        f=pd.DataFrame();f.attrs.update(imt_universe_size=1,imt_missing_or_stale=["A.NS"])
        fin.run_scheduled_market_rank.return_value=f
        with tempfile.TemporaryDirectory() as d:
            worker=svc.Scheduler(fin,store=ResultStore(d+"/results.sqlite3"),now=lambda:t("2026-12-26 14:30"))
            job=svc.market_rank_job(fin.DEFAULT_FNO_TICKERS,"1d")
            worker.run_job(job)
            result=worker.read(job)
            self.assertIsNone(result["frame"]);self.assertEqual(result["phase"],"unavailable")
            self.assertFalse(worker._due(job,worker.now(),__import__("time").monotonic()))
            worker.store.db.close()
    def test_ui_truthfully_reports_missing(self):
        st=Mock();ns={"st":st,"_scan_candle_label":str}
        funcs({"_show_market_rank_pending"},ns)
        ns["_show_market_rank_pending"]({"phase":"unavailable","target":"24-Dec-2026"})
        self.assertIn("Verified candle data unavailable",st.warning.call_args.args[0])
if __name__=="__main__":main()
