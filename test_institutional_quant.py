"""Synthetic fixtures only; no actual performance claims."""
import ast
from pathlib import Path
from unittest import TestCase, main
from unittest.mock import Mock
import numpy as np
import pandas as pd
import scanner_engine as se
from institutional_quant import trading_observation, investment_observation, rank_trading,rank_investment
TZ="Asia/Kolkata"
COLS=["Open","High","Low","Close","Volume"]
def hist(days=6):
    # Baseline same-slot observations at 5m with fully covered previous sessions.
    sessions=pd.bdate_range("2026-12-15",periods=days)
    return pd.concat([pd.DataFrame([[100,100.15,99.85,100.03,70000]]*75,columns=COLS,
        index=pd.date_range(str(day.date())+" 09:15",periods=75,freq="5min",tz=TZ)) for day in sessions])
def current(data):
    return pd.DataFrame(data,columns=COLS,index=pd.date_range("2026-12-24 09:15",periods=len(data),freq="5min",tz=TZ))
def daily(n=150):
    import nse_calendar as nse
    labels=pd.date_range(end="2026-12-24",periods=max(n*2, n+50),tz=TZ)
    t=pd.DatetimeIndex([d for d in labels if nse.session(d.date()) is not None][-n:])
    c=100*np.exp(np.arange(n)*.002+.007*np.sin(np.arange(n)*1.2))
    return pd.DataFrame({"Open":c*.999,"High":c*1.004,"Low":c*.996,"Close":c,"Volume":np.full(n,200000)},index=t)
def mirror(d):
    x=d.copy()
    x[["Open","Close"]]=200-x[["Open","Close"]]
    x["High"]=200-d.Low;x["Low"]=200-d.High
    return x
class QuantTests(TestCase):
    def test_opening_expansion_both_sides_and_no_lookahead(self):
        d=pd.concat([hist(),current([[100,100.65,99.98,100.62,150000],[100.62,100.7,98,98.1,900000]])])
        cutoff=pd.Timestamp("2026-12-24 09:20",tz=TZ)
        a=se.institutional_observation(d,"5m",cutoff)
        b=se.institutional_observation(d.iloc[:-1],"5m",cutoff)
        self.assertEqual(a,b);self.assertEqual(a["stage"],"Expansion");self.assertEqual(a["side"],"LONG")
        self.assertAlmostEqual(a["slot_rvol"],150000/70000,places=3)
        self.assertEqual(se.institutional_observation(mirror(d),"5m",cutoff)["side"],"SHORT")
        # Exact cutoff precedes first completed current session candle.
        self.assertIsNone(se.institutional_observation(d,"5m",cutoff+pd.Timedelta(minutes=10)))
    def test_thin_and_wrong_candle_excluded(self):
        for x in ([100,100.65,99.98,100.62,100],
                  [100,100.65,99.98,100.06,150000],
                  [100,110,100,109.9,150000]):
            a=trading_observation(pd.concat([hist(),current([x])]),"5m")
            self.assertTrue(a is None or a["stage"]=="Not qualified")
    def test_gradual_expansion_under_2_5(self):
        d=pd.concat([hist(),current([[100,100.17,99.98,100.12,70000],
            [100.12,100.26,100.1,100.22,75000],[100.22,100.35,100.21,100.32,80000],
            [100.32,100.83,100.31,100.80,105000]])])
        r=trading_observation(d,"5m")
        self.assertEqual(r["stage"],"Expansion");self.assertEqual(r["slot_rvol"],1.5)
    def test_watch_and_rank(self):
        d=pd.concat([hist(),current([[100,100.16,99.99,100.12,70000],[100.12,100.26,100.10,100.22,75000],
            [100.22,100.36,100.21,100.32,80000],[100.31,100.36,100.28,100.35,84000]])])
        r=trading_observation(d,"5m")
        self.assertEqual(r["stage"],"Watch")
        ranks=rank_trading([dict(r,ticker="WATCH"),dict(r,ticker="EX",stage="Expansion",score=1),dict(r,ticker="NO",stage="Not qualified")])
        self.assertEqual([v["ticker"] for v in ranks],["EX","WATCH"])
    def test_missing_history_and_damaged_bars(self):
        x=current([[100,100.65,99.98,100.62,150000]])
        self.assertIsNone(trading_observation(pd.concat([hist(4),x]),"5m"))
        bad=pd.concat([hist(),x,x]);self.assertIsNone(trading_observation(bad,"5m"))
        missing=current([[100,100.3,99.99,100.25,100000]]*3).drop(pd.Timestamp("2026-12-24 09:20",tz=TZ))
        self.assertIsNone(trading_observation(pd.concat([hist(),missing]),"5m"))
        x.iloc[-1,1]=99;self.assertIsNone(trading_observation(pd.concat([hist(),x]),"5m"))
    def test_periodic_and_investment_completed_prefix(self):
        d=daily()
        cutoff=pd.Timestamp("2026-12-24 15:30",tz=TZ)
        a=se.institutional_observation(d,"1d",cutoff,investment=True)
        extra=d.iloc[[-1]].copy();extra.index=pd.DatetimeIndex([pd.Timestamp("2026-12-25",tz=TZ)])
        self.assertEqual(a,se.institutional_observation(pd.concat([d,extra]),"1d",cutoff,investment=True))
        self.assertIsNotNone(se.institutional_observation(d,"1d",cutoff))
        self.assertIsNone(investment_observation(d.tail(126)))
        self.assertIsNone(investment_observation(d.assign(Volume=1)))
        jump=d.copy();jump.iloc[-10:,:4]*=2
        self.assertIsNone(investment_observation(jump))
        self.assertGreater(a["momentum_6_1_pct"],a["momentum_3_1_pct"])
        # Skip last month of momentum calculation, although risk changes.
        d.iloc[-21:,:4]*=1.03
        b=investment_observation(d)
        self.assertAlmostEqual(a["momentum_6_1_pct"],b["momentum_6_1_pct"])
    def test_investment_rank_cross_section(self):
        a=investment_observation(daily())
        rows=[dict(a,ticker=f"S{i}",momentum_6_1_pct=i,momentum_3_1_pct=i) for i in range(10)]
        self.assertEqual(rank_investment(rows[:9]),[])
        self.assertEqual(rank_investment(rows)[0]["ticker"],"S9")
        self.assertEqual(rank_investment(rows),rank_investment(list(reversed(rows))))
    def test_original_rank_and_admin_only(self):
        o=pd.DataFrame([dict(Ticker="A",PremiumTier=3,TechnicalScore=50),dict(Ticker="B",PremiumTier=1,TechnicalScore=99)])
        self.assertEqual(se.rank_scan(o).Ticker.tolist(),["A","B"])
        source=Path(__file__).with_name("fin1.py").read_text()
        f=next(n for n in ast.parse(source).body if isinstance(n,ast.FunctionDef) and n.name=="_render_institutional_shadow")
        st=Mock()
        env={"_verified_private_admin":lambda:False,"st":st}
        exec(compile(ast.Module(body=[f],type_ignores=[]),"fin1.py","exec"),env)
        o.attrs["imt_institutional_shadow"]={"rows":[{"secret":"X"}]}
        env["_render_institutional_shadow"](o);st.expander.assert_not_called()
        from customer_view import project_shortlist
        self.assertEqual(project_shortlist(o).attrs,{})
    def test_integration_before_existing_filter_and_empty_result(self):
        source=Path(__file__).with_name("fin1.py").read_text()
        f=next(n for n in ast.parse(source).body if isinstance(n,ast.FunctionDef) and n.name=="_scan_custom_universe_core")
        code=ast.get_source_segment(source,f)
        self.assertLess(code.index("scanner_engine.institutional_observation"),code.index("if min_return_pct"))
        self.assertIn("empty.attrs.update(quant_meta())",code);self.assertIn("result.attrs.update(quant_meta())",code)
if __name__=="__main__":main()
