"""Synthetic regression: combined rank, exact timeframe, original gates, safe display."""
import ast
from pathlib import Path
from unittest import TestCase,main
from unittest.mock import Mock,patch
from types import SimpleNamespace
import pandas as pd
import numpy as np
import scanner_engine as se
from institutional_quant import hybrid_rank,investment_context,HYBRID_WEIGHTS
from customer_view import project_shortlist
TF=("5m","10m","15m","30m","1h","4h","1d","1w","1mo")
TZ="Asia/Kolkata"
def base(tf="5m"):
    return pd.DataFrame([
        {"Ticker":"A","Direction":"LONG","TechnicalScore":80,"PremiumTier":1,"MomentumSpike":0,"Timeframe":tf},
        {"Ticker":"B","Direction":"LONG","TechnicalScore":79,"PremiumTier":1,"MomentumSpike":0,"Timeframe":tf},
        {"Ticker":"C","Direction":"SHORT","TechnicalScore":78,"PremiumTier":3,"MomentumSpike":0,"Timeframe":tf}])
def factors():
    return [dict(ticker=t,momentum_6_1_pct=i,momentum_3_1_pct=i,annualized_vol_pct=20,
          drawdown_60_pct=-10,median_value_cr_proxy=10) for i,t in enumerate(["A","C",*["X"+str(i) for i in range(7)],"B"])]
def trade():
    return [dict(ticker="A",stage="Expansion",side="LONG",score=50),
            dict(ticker="B",stage="Expansion",side="LONG",score=100),
            dict(ticker="C",stage="Expansion",side="SHORT",score=90),
            dict(ticker="EXTRA",stage="Expansion",side="LONG",score=100)]
def extract(path,names,env):
    tree=ast.parse(Path(__file__).with_name(path).read_text())
    nodes=[i for i in tree.body if isinstance(i,(ast.FunctionDef,ast.ClassDef)) and i.name in names]
    exec(compile(ast.Module(body=nodes,type_ignores=[]),path,"exec"),env)
class HybridRankTest(TestCase):
    def test_every_timeframe(self):
        for tf in TF:
            with self.subTest(tf=tf):
                d=base(tf);r=hybrid_rank(d,trade(),factors(),horizon="intraday" if tf in TF[:4] else "positional",timeframe=tf)
                self.assertEqual(r.Ticker.tolist(),["C","B","A"])
                self.assertEqual(r.QualityRank.tolist(),[1,2,3])
                self.assertEqual(set(r.Ticker),set(d.Ticker))
                self.assertEqual(r.CombinedEvidence.tolist(),["Both models"]*3)
    def test_weight_specific_and_missing_fallback(self):
        d=base()
        r=hybrid_rank(d,trade(),[],horizon="intraday",timeframe="5m").set_index("Ticker")
        self.assertAlmostEqual(r.loc["A","CombinedRankScore"],80+.15*(50-80))
        self.assertAlmostEqual(r.loc["B","CombinedRankScore"],79+.15*(100-79))
        d=se.rank_scan(d)
        r=hybrid_rank(d,[],[],horizon="intraday",timeframe="5m")
        self.assertEqual(r.Ticker.tolist(),d.Ticker.tolist())
        self.assertEqual(r.CombinedRankScore.tolist(),d.TechnicalScore.tolist())
        self.assertTrue(r.QuantInvestmentScore.isna().all())
        self.assertTrue(r.CombinedEvidence.eq("Original only").all())
    def test_5m_first_candle_and_watch_priority(self):
        d=base();d["AccelerationPriority"]=[1,2,0];d["AccelerationScore"]=[90,50,np.nan]
        r=hybrid_rank(d,trade(),factors(),horizon="intraday",timeframe="5m")
        self.assertEqual(r.Ticker.tolist(),["B","A","C"])
    def test_opposition_and_short_momentum(self):
        f=investment_context(factors())
        self.assertGreater(f["B"][0],f["A"][0]);self.assertGreater(f["A"][1],f["B"][1])
        d=base();r=hybrid_rank(d,[dict(ticker="C",stage="Expansion",side="LONG",score=100)],factors(),horizon="intraday",timeframe="5m").set_index("Ticker")
        self.assertEqual(r.loc["C","QuantTradingScore"],0)
        self.assertGreater(r.loc["C","QuantInvestmentScore"],0)
        self.assertEqual(investment_context(factors()[:9]),{})
    def test_investment_long_only_and_period_weights(self):
        for tf in ("1d","1w","1mo"):
            d=base(tf).drop(columns=["Direction"])
            r=hybrid_rank(d,trade(),factors(),horizon="investment",timeframe=tf)
            self.assertEqual(r.Ticker.iloc[0],"B")
            f=investment_context(factors())
            value=r.set_index("Ticker").loc["B","CombinedRankScore"]
            self.assertAlmostEqual(value, .40*79+.15*100+.45*f["B"][0],places=3)
    def test_mixed_timeframe_fails_and_public_no_private_fields(self):
        d=base();d.loc[0,"Timeframe"]="30m"
        with self.assertRaises(ValueError):hybrid_rank(d,trade(),factors(),horizon="intraday",timeframe="5m")
        r=hybrid_rank(base(),trade(),factors(),horizon="intraday",timeframe="5m")
        pub=project_shortlist(r)
        self.assertEqual(pub.Stock.tolist(),r.Ticker.tolist())
        self.assertNotIn("CombinedRankScore",pub.columns);self.assertNotIn("QuantTradingScore",pub.columns)
        self.assertEqual(pub.attrs,{})
    def test_daily_context_uses_selected_boundary_and_no_future(self):
        from unittest.mock import MagicMock
        from threading import RLock
        from test_institutional_quant import daily
        boundary=pd.Timestamp("2026-12-18 15:30",tz=TZ)
        df=daily(230)
        expected=se.expected_completed_end("1d",boundary)
        get=Mock(return_value={"A":df})
        def verify(d,tf,cutoff,end):
            x=se.completed_bars(d,tf,cutoff)
            return x if se.candle_end_times(x.index[-1:],tf)[0]==end else None
        env={"scanner_engine":se,"_QUANT_DAILY_CONTEXT":{},"_CLOSED_CACHE_LOCK":RLock(),
             "time_module":SimpleNamespace(monotonic=lambda:1),"_scan_batch_ohlcv":get,
             "_verified_completed_history":verify}
        extract("fin1.py",{"_cached_institutional_daily"},env)
        rows,above=env["_cached_institutional_daily"](("A",),boundary)
        self.assertEqual(len(rows),1);self.assertEqual(rows[0]["close"],df.loc[df.index.normalize()==boundary.normalize(),"Close"].iloc[-1])
        self.assertTrue(above["A"])
        get.assert_called_once_with(["A"],"1d","1y",completed_only=True,cutoff=expected)
        env["_cached_institutional_daily"](("A",),boundary);self.assertEqual(get.call_count,1)
    def test_jobs_separate(self):
        from dataclasses import dataclass
        import hashlib,json
        env={"dataclass":dataclass,"SCHEMA":"test","hashlib":hashlib,"json":json,"scanner_engine":se}
        extract("market_data_service.py",{"Job","investment_job"},env)
        fin=SimpleNamespace(INVESTMENT_CANDIDATE_TICKERS=["A"])
        jobs=[env["investment_job"](fin,timeframe=tf) for tf in ("1d","1w","1mo")]
        self.assertEqual([j.interval for j in jobs],["1d","1w","1mo"])
        self.assertEqual(len({j.key for j in jobs}),3)
        self.assertEqual([j.clock_tf for j in jobs],["1d","1w","1mo"])
    def test_integration_and_ordinary_route_gate(self):
        src=Path(__file__).with_name("fin1.py").read_text()
        core=next(n for n in ast.parse(src).body if isinstance(n,ast.FunctionDef) and n.name=="_scan_custom_universe_core")
        text=ast.get_source_segment(src,core)
        self.assertLess(text.index("enrich_candidates(result"),text.index("rank_with_institutional_context"))
        self.assertIn('investment_above200.get(tkr) is not True',text)
        st=Mock();st.toggle.return_value=False
        rank=Mock(); private=Mock();manual=Mock()
        ns={"st":st,"_verified_live_research":lambda _:False,"_render_subscription_gate":lambda **kw:True,
            "_private_render_paid_investment_tab":private,"_render_ranked_investment_market":rank,
            "render_objective_analytics":manual,"render_historical_tier_lab":Mock(),"INVESTMENT_CANDIDATE_TICKERS":["A"]}
        extract("fin1.py",{"render_paid_investment_tab"},ns)
        ns["render_paid_investment_tab"]();rank.assert_called_once();private.assert_not_called();manual.assert_not_called()
        ns["_verified_live_research"]=lambda _:True
        ns["render_paid_investment_tab"]();private.assert_called_once()
if __name__=="__main__":main()
