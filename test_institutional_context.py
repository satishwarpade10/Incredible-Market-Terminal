"""Offline synthetic regressions; no actual institution/option attribution."""
import unittest
from types import SimpleNamespace
from institutional_context import parse_book, sustained_depth, aligned_return, PeerContext, context_adjustment
from first_candle_momentum import State, Bar, Monitor
from momentum_window import WindowBook
from test_momentum_window import signal, state
from test_first_candle import ts, T
from customer_view import project_momentum_windows

def packet(swapped=False):
    b=[dict(flag=1,price=10000-i,quantity=300) for i in range(3)]
    a=[dict(flag=0,price=10002+i,quantity=100) for i in range(3)]
    if swapped:b,a=a,b
    return dict(best_5_buy_data=b,best_5_sell_data=a)

class ContextTests(unittest.TestCase):
    def test_swapped_arrays_and_correct_flags(self):
        expected=parse_book(packet())
        self.assertEqual(expected,parse_book(packet(True)))
        self.assertAlmostEqual(expected.spread, .02, places=4)
        self.assertEqual(expected.imbalance,.5)
    def test_crossed_locked(self):
        p=packet()
        for ask in (9999,10000):
            p['best_5_sell_data'][0]['price']=ask
            self.assertIsNone(parse_book(p))
    def test_missing_partial_or_wrong_flags(self):
        p=packet()
        p['best_5_buy_data'][0].pop('flag')
        self.assertIsNone(parse_book(p))
        for e in p['best_5_buy_data']+p['best_5_sell_data']:e.pop('flag',None)
        self.assertIsNone(parse_book(p).imbalance)
        p['best_5_buy_data'][0]['flag']=2
        self.assertIsNone(parse_book(p))
    def test_bad_quantity_duplicate_price_and_thin_book(self):
        p=packet();p['best_5_buy_data'][0]['quantity']=float('nan')
        self.assertIsNone(parse_book(p))
        p=packet();p['best_5_buy_data'][0]['price']=p['best_5_buy_data'][1]['price']
        self.assertIsNone(parse_book(p))
        p=packet();p['best_5_buy_data'].pop()
        self.assertIsNone(parse_book(p).imbalance)
    def test_persistent_depth_both_sides(self):
        for sign in (1,-1):
            self.assertEqual(sustained_depth([(82,.3*sign),(90,.5*sign),(99,.4*sign)],100),(.4*sign,3))
    def test_no_stale_duplicates_or_mixed_depth(self):
        for values in ([(79,.4),(80,.4),(81,.4)],[(94,.3),(94,.4),(95,.5)],[(90,.4),(95,None),(99,.4)],[(92,.4),(94,-.5),(99,.02)],[(101,.4),(102,.4),(103,.4)]):
            self.assertIsNone(sustained_depth(values,100)[0])
    def test_no_quote_only_depth(self):
        s=State();t=ts('09:15')
        s.ingest(t,100,100,99,99,.01,.5)
        for i in range(1,15):s.ingest(t+i,100,100,99,99,.01,.5)
        self.assertEqual(len(s.depth_samples),0)
        s.ingest(t+15,101,200,99,99,.01,.5)
        self.assertEqual(len(s.depth_samples),1)
        s.ingest(t+100,102,300,99,99,.01,.5)
        self.assertFalse(s.depth_samples)
    def test_aligned_five_minute_and_no_lookahead(self):
        t=int(ts('11:00'));s=State()
        for i in range(5):
            u=t+i*60;s.bars.append(Bar(u,u,u+55,100+i,102+i,99+i,101+i,100,1e5,n=5,covered=True))
        s.bars.append(Bar(t+300,t+301,t+301,200,200,200,200,100,1e4,n=1,covered=True))
        s.last_ts=t+301
        self.assertAlmostEqual(aligned_return(s,t+300,t-3600,t+301),5)
        self.assertIsNone(aligned_return(s,t+300,t-3600,t+317))
        s.bars[1].covered=False
        self.assertIsNone(aligned_return(s,t+300,t-3600,t+301))
    def test_opening_shortened_aligned_window(self):
        t=int(ts('09:15'));s=State()
        s.bars.append(Bar(t,t,t+55,100,102,99,101,100,1e5,n=5,covered=True));s.last_ts=t+61
        self.assertAlmostEqual(aligned_return(s,t+60,t,t+61),1)
        self.assertIsNone(aligned_return(s,t+60,t-60,t+61))
    def test_peer_coverage_and_exclude_self(self):
        allowed={T,*[str(i) for i in range(20)]}
        sectors={t:'bank' for t in (T,'0','1','2','3')}
        returns={t:.2 for t in allowed};returns[T]=1
        context=PeerContext(allowed,sectors,returns).relative(T)
        self.assertAlmostEqual(context['market_pp'],.8)
        self.assertAlmostEqual(context['sector_pp'],.8)
        self.assertEqual(context['sector_peers'],4)
        sparse=PeerContext(allowed,sectors,{T:1,'0':.2}).relative(T)
        self.assertIsNone(sparse['market_pp']);self.assertIsNone(sparse['sector_pp'])
    def test_score_bounded_symmetric_neutral(self):
        strong=dict(market_pp=100,sector_pp=100,depth=1)
        self.assertEqual(context_adjustment(1,strong),8)
        self.assertEqual(context_adjustment(-1,strong),-8)
        self.assertEqual(context_adjustment(1,{}),0)
    def test_shadow_score_is_private_and_baseline_rank_unchanged(self):
        t=ts('11:01:01');b=WindowBook()
        s=signal(t);s['institutional_context']=dict(market_pp=.6,sector_pp=.6,depth=.5)
        b.consider(T,s,state(t),t)
        b.consider('BASE.NS',signal(t,score=s['score']+1),state(t),t)
        rows=b.rows([T,'BASE.NS'],t,True)
        self.assertEqual(rows[0]['Ticker'],'BASE.NS')
        self.assertGreater(rows[1]['Shadow context score'],rows[0]['Shadow context score'])
        view=project_momentum_windows(rows)
        self.assertFalse(any('Shadow' in c or 'depth' in c or 'peer' in c for c in view.columns))
        self.assertEqual(list(view['Rank']),[1,2])

if __name__=='__main__':unittest.main()
