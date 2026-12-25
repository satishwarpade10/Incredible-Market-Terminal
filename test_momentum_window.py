"""Synthetic live-tick lifecycle regression tests; no broker calls."""
import ast
from pathlib import Path
import unittest
import pandas as pd
from types import SimpleNamespace
from first_candle_momentum import Monitor,State,Bar
from momentum_window import Move, WindowBook, REVIEW, END
from customer_view import project_momentum_windows,momentum_cards_html
from test_first_candle import ts,do_signal,T

def state(t,price=100.4,spread=.025):
    return SimpleNamespace(last_ts=t,spread=spread,bars=[SimpleNamespace(c=price)])

def signal(t,side=1,score=82,move=.4):
    return dict(side=side,detected=t,start=int(t)//60*60-60,price=100.4 if side==1 else 99.6,
                trigger=100,score=score,value=.5,move=move,bucket_move=move,expansion=2,
                compression=1.2,pressure=1.5)

class TestWindow(unittest.TestCase):
    def setUp(self):self.t=ts('11:01:01')
    def create(self,side=1):
        b=WindowBook()
        p=100.4 if side==1 else 99.6
        b.consider(T,signal(self.t,side),state(self.t,p),self.t)
        self.assertIn(T,b.moves)
        return b,b.moves[T]
    def test_new_rank_and_actual_reference(self):
        b,m=self.create()
        q=signal(self.t,score=96)
        b.consider("TOP.NS",q,state(self.t,100.45,.01),self.t)
        rows=b.rows([T,"TOP.NS"],self.t,True)
        self.assertEqual([r["Ticker"] for r in rows],["TOP.NS",T])
        self.assertEqual(rows[0]["Reference cash (₹)"],100.45)
        self.assertEqual(rows[0]["Stage"],"Fresh")
    def test_missing_or_wide_cash_spread(self):
        for spread in (None,.151,float("nan")):
            b=WindowBook();b.consider(T,signal(self.t),state(self.t,spread=spread),self.t)
            self.assertFalse(b.moves)
    def test_chase_and_late_rejection(self):
        for price,t in ((101,self.t),(100.4,ts('15:00:01'))):
            b=WindowBook();b.consider(T,signal(t),state(t,price),t);self.assertFalse(b.moves)
        b=WindowBook();b.consider(T,signal(self.t,move=1.8),state(self.t),self.t);self.assertFalse(b.moves)
    def test_expired_detection_and_wrong_direction(self):
        b=WindowBook()
        b.consider(T,signal(self.t),state(self.t+16),self.t+16);self.assertFalse(b.moves)
        b.consider(T,signal(self.t),state(self.t,100.1),self.t);self.assertFalse(b.moves)
    def test_horizon_all_ticks_and_checkpoint_no_lookahead(self):
        for side in (1,-1):
            b,m=self.create(side)
            m.milestone=5.0 # isolate horizon lifecycle; milestone has separate tests
            for elapsed in range(1,END+1):
                p=m.reference*(1+side*elapsed/100000)
                b.tick(T,self.t+elapsed,p,.025,safer_vwap(side))
                m.advance(self.t+elapsed)
                if elapsed==300:self.assertEqual(m.stage,"Tracking")
                if elapsed==REVIEW:self.assertEqual(m.stage,"20-minute review")
                if elapsed<END:self.assertIsNone(m.end)
            self.assertEqual(m.stage,"Window ended")
            self.assertAlmostEqual(m.review20,1.2,places=6)
            self.assertAlmostEqual(m.review30,1.8,places=6)
            self.assertEqual(m.review30_at,self.t+END)
            self.assertAlmostEqual(m.best,1.8)
            b.tick(T,self.t+END+1,m.reference*2,.025,safer_vwap(side))
            self.assertAlmostEqual(m.best,1.8)
    def test_before_checkpoint_tick_only(self):
        b,m=self.create()
        m.milestone=20.0
        for e in range(10,1200,10):b.tick(T,self.t+e,100.4+e*.0002,.025,99)
        b.tick(T,self.t+1201,110,.025,99)
        self.assertEqual(m.review20_at,self.t+1190)
        self.assertAlmostEqual(m.review20,(100.4+1190*.0002)/100.4*100-100)
    def test_no_fake_checkpoint_after_stale(self):
        b,m=self.create();m.advance(self.t+16)
        self.assertEqual(m.stage,"Data interrupted");self.assertIsNone(m.review20);self.assertIsNone(m.review30)
        b.tick(T,self.t+1200,110,.02,99)
        self.assertIsNone(m.review20)
    def test_breakout_loss_early_invalidates(self):
        b,m=self.create();b.tick(T,self.t+5,99.95,.02,99)
        self.assertEqual(m.stage,"Momentum weakened")
        self.assertIsNotNone(m.end)
        self.assertLess(m.worst,0)
    def test_chase_flag_not_reset(self):
        b,m=self.create();m.milestone=5.0;b.tick(T,self.t+4,100.8,.02,99)
        self.assertEqual(m.stage,"Tracking")
        b.tick(T,self.t+6,100.45,.02,99)
        m.advance(self.t+6);self.assertEqual(m.stage,"Tracking")
    def test_same_direction_cooldown(self):
        b,m=self.create();b.tick(T,self.t+5,99.9,.02,99)
        b.consider(T,signal(self.t+100),state(self.t+100),self.t+100)
        self.assertEqual(b.moves[T].detected,self.t)
    def test_first_candle_weakens(self):
        b,m=self.create()
        b.evaluate(T,state(self.t+5),None,self.t+5)
        self.assertEqual(m.stage,"Momentum weakened")
    def test_sampled_feed_and_disconnect(self):
        monitor=Monitor();monitor.configure([T])
        self.assertTrue(do_signal(monitor,ts('11:00')))
        r=monitor.window_snapshot([T],self.t,True)
        self.assertEqual(len(r),1)
        self.assertEqual(r[0]["Stage"],"Fresh")
        self.assertFalse(monitor.window_snapshot([T],self.t,False))
        monitor.step(self.t+1,False)
        self.assertFalse(monitor.window_snapshot([T],self.t+1,True))
        self.assertEqual(monitor.window_history([T])[0]["Stage"],"Data interrupted")
    def test_customer_allowlist_and_rank(self):
        b,m=self.create();r=b.rows([T],self.t,True)
        r[0]["Reason"]="<script>PRIVATE RULE</script>"
        v=project_momentum_windows(r);h=momentum_cards_html(v)
        self.assertEqual(v.iloc[0]["Rank"],1)
        self.assertIn("#1 · TEST",h);self.assertIn("Latest cash",h)
        self.assertNotIn("PRIVATE RULE",h+v.to_csv(index=False))
        self.assertNotIn("Score",v.columns)
        self.assertNotIn("Cash spread (%)",v.columns)
        m.finish(self.t+1,"reason")
        v=project_momentum_windows(b.rows([T],self.t+1,True))
        self.assertTrue(pd.isna(v.iloc[0]["Rank"]))
        self.assertIn("Last known cash",momentum_cards_html(v))
    def test_gradual_volume_buildup_before_large_spike(self):
        start=ts("11:00"); now=start+61
        s=State()
        for j,v in enumerate((10000,10000,10000,16000,16000,16000)):
            t=int(start)-360+j*60
            s.bars.append(Bar(t,t,t+55,300,300.12,299.9,300.02,v,300*v,5,True))
        s.bars.append(Bar(int(start),start,start+55,300.02,300.82,300,300.80,16000,4_810_000,5,True))
        s.bars.append(Bar(int(start)+60,start+61,start+61,300.80,300.80,300.80,300.80,100,30080,1,True))
        s.last_ts=now;s.vwap=299.9;s.prior=300;s.spread=.025
        a=s.evaluate(now)
        self.assertIsNotNone(a)
        self.assertLess(a["local"],1.35)
        self.assertGreaterEqual(a["pressure"],1.4)
    def test_tracking_survives_expiry_of_first_candle_signal(self):
        b,m=self.create()
        for e in range(10,251,10):b.tick(T,self.t+e,100.4,.02,99)
        b.evaluate(T,SimpleNamespace(bars=[]),None,self.t+250)
        self.assertEqual(m.stage,"Tracking")
        self.assertIsNone(m.end)
    def test_up_and_down_observed_milestone_alert(self):
        for side in (1,-1):
            b,m=self.create(side)
            p=m.reference*(1+side*m.milestone/100)
            b.tick(T,self.t+4,p,.025,safer_vwap(side))
            self.assertEqual(m.stage,"Milestone reached")
            row=b.rows([T],self.t+4,True)[0]
            self.assertEqual(row["Alert at"],"11:01:05")
            self.assertAlmostEqual(m.signed(m.observed),m.milestone)
            self.assertIsNotNone(m.end)
            projected=project_momentum_windows([row])
            self.assertNotIn("Cash move milestone (%)",projected.columns)
    def test_early_stall_review(self):
        b,m=self.create()
        for e in range(10,601,10):b.tick(T,self.t+e,100.41,.02,99)
        now=self.t+600;start=int(now)//60*60-180
        candles=[Bar(start+j*60,start+j*60,start+j*60+55,100.43,100.45,100.40,100.41,10000,1004000,5,True) for j in range(3)]
        b.evaluate(T,SimpleNamespace(bars=candles),None,now)
        self.assertEqual(m.stage,"Momentum stalled")
        self.assertIsNotNone(m.end)
    def test_ui_role_gate(self):
        src=ast.parse(Path(__file__).with_name("fin1.py").read_text())
        f=next(n for n in src.body if isinstance(n,ast.FunctionDef) and n.name=="_render_first_candle_momentum")
        ns={"_verified_private_admin":lambda:False,"_verified_live_research":lambda key:False}
        exec(compile(ast.Module(body=[f],type_ignores=[]),"ui","exec"),ns)
        ns["_render_first_candle_momentum"]([T],"fno_index") # denied before touching Streamlit
        ns["_verified_live_research"]=lambda key:True
        ns["_render_first_candle_momentum"]([T],"swing") # wrong module denied

def safer_vwap(side):return 99 if side==1 else 101
if __name__=="__main__":unittest.main(verbosity=2)
