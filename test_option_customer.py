"""Customer option observation projection and UI gate; offline/synthetic only."""
import ast
from pathlib import Path
from unittest import TestCase,main
from unittest.mock import patch
from types import SimpleNamespace
from contextlib import nullcontext
import pandas as pd
from customer_view import project_option_windows,option_cards_html,OPTION_COLUMNS
from option_momentum import OptionResearch
from test_option_momentum import contract,filled,event,quote,T,D
from test_first_candle import ts

def options(stock=T,side=1,s=15,now=None):
    t=ts('11:01:01');now=t if now is None else now
    c=contract(ticker=stock,kind='CE' if side==1 else 'PE')
    p=OptionResearch();p.new_day(D);p.catalog={stock:(c,)};p.register([c]);p.tapes[c.token]=filled(t)
    p.evaluate([dict(event(t,side=side),ticker=stock)],t)
    row=p.snapshot(t,True)[1][0]
    row['Contract']=stock.removesuffix('.NS')+'28JAN271020'+('CE' if side==1 else 'PE')
    row['Research score']=s
    row['Private criteria']='SECRET'
    return row

def cash(stock=T,side=1,stage='Fresh',score=80,trade='11:01:01'):
    return {'Ticker':stock,'Direction':'Rising' if side==1 else 'Falling','Stage':stage,
            'Observed at':'11:01:01','Last trade':trade,'Reference cash (₹)':1000,'Last cash (₹)':1001,
            'Age (sec)':0,'Score':score,'Shadow context score':score,'Reason':'SECRET'}

class OptionCustomerTests(TestCase):
    def setUp(self):self.t=ts('11:01:01')
    def view(self,rows=None,cash_rows=None,now=None,tickers=(T,)):
        return project_option_windows([options()] if rows is None else rows,[cash()] if cash_rows is None else cash_rows,tickers,self.t if now is None else now)
    def test_rank_combines_option_and_context_without_exposure(self):
        other='ABC.NS'; rows=[options(s=5),options(other,-1,s=15)]
        v=self.view(rows,[cash(score=80),cash(other,-1,score=75)],tickers=(T,other))
        self.assertEqual(list(v),list(OPTION_COLUMNS))
        self.assertEqual(v.Stock.tolist(),['ABC','INDUSINDBK'])
        self.assertEqual(v.Rank.tolist(),[1,2])
        self.assertEqual(v['Observed direction'].tolist(),['Falling','Rising'])
        html=option_cards_html(v,dark=True)
        for hidden in ('SECRET','Research score','Shadow context score','OI (raw)','Buy now'):
            self.assertNotIn(hidden,html+v.to_csv(index=False))
        self.assertIn('Last traded premium',html)
        self.assertIn('@media(max-width:520px)',html)
    def test_no_cash_unverified_wrong_direction_or_new_event(self):
        for c in ([],[cash(side=-1)],[dict(cash(),**{'Observed at':'11:02:01'})],[cash(stage='Milestone reached')]):
            self.assertTrue(self.view(cash_rows=c).empty)
        self.assertTrue(self.view(rows=[dict(options(),Contract=None)]).empty)
        self.assertTrue(self.view(rows=[dict(options(),Status='Awaiting verified premium')]).empty)
        self.assertTrue(self.view(tickers=('ABC.NS',)).empty)
    def test_stale_quote_cash_and_wide_spread(self):
        self.assertTrue(self.view(now=self.t+16).empty)
        self.assertTrue(self.view(rows=[dict(options(),**{'Quote time (IST)':'11:00:40'})]).empty)
        self.assertTrue(self.view(rows=[dict(options(),**{'Option trade time (IST)':'11:00:40'})]).empty)
        self.assertTrue(self.view(rows=[dict(options(),**{'Last ask':13})]).empty)
        self.assertTrue(self.view(cash_rows=[cash(trade='11:00:40')]).empty)
        self.assertTrue(self.view(rows=[dict(options(),**{'Last premium':None})]).empty)
    def test_tracking_and_review_no_new_rank(self):
        v=self.view(cash_rows=[cash(stage='Tracking')])
        self.assertEqual(v.iloc[0].Stage,'Tracking');self.assertTrue(pd.isna(v.iloc[0].Rank))
        r=dict(options(),Status='20-minute review',**{'Quote time (IST)':'11:21:01','Option trade time (IST)':'11:21:01'})
        v=self.view([r],[cash(stage='20-minute review',trade='11:21:01')],self.t+1200)
        self.assertEqual(v.iloc[0].Stage,'20-minute review')
        self.assertEqual(v.iloc[0]['Review at (IST)'],'11:21:01')
        self.assertTrue(pd.isna(v.iloc[0].Rank))
        self.assertTrue(self.view([r],[cash(stage='Tracking',trade='11:31:01')],self.t+1800).empty)
    def test_ended_review_without_old_price_and_expiry(self):
        row=dict(options(),Ended=True,Status='Premium weakening review',**{'Alert at (IST)':'11:01:06'})
        v=self.view([row],[],self.t+5)
        self.assertEqual(v.iloc[0].Stage,'Premium weakening')
        self.assertTrue(pd.isna(v.iloc[0]['Last premium (₹)']))
        self.assertNotIn('Last traded premium',option_cards_html(v))
        self.assertTrue(self.view([row],[],self.t+306).empty)
        self.assertTrue(self.view([dict(row,Contract=None)],[],self.t+5).empty)
    def test_reject_future_or_malformed_and_duplicate(self):
        for field,val in [('Stock','NOPE.NS'),('Contract','<script>'),('Expiry','2026-12-24'),('Confirmed (IST)','11:02:01'),('Last premium',float('inf')),('Quote time (IST)','11:02:01')]:
            self.assertTrue(self.view([dict(options(),**{field:val})]).empty,field)
        self.assertEqual(len(self.view([options(),options()])),1)
    def test_snapshot_interrupted_between_evaluations(self):
        p=OptionResearch();p.new_day(D);c=contract();p.catalog={T:(c,)};p.register([c]);p.tapes[c.token]=filled(self.t)
        p.evaluate([event(self.t)],self.t)
        p.tapes[c.token].ingest(quote(self.t+5,9.7,200))
        rows=p.snapshot(self.t+5,True)[1]
        self.assertIsNone(rows[0]['Last premium'])
        p.evaluate([event(self.t)],self.t+5)
        self.assertEqual(p.snapshot(self.t+5,True)[1][0]['Alert at (IST)'],'11:01:06')
    def test_quote_coverage_fails_closed(self):
        p=OptionResearch();p.new_day(D);c=contract();p.catalog={T:(c,)};p.register([c]);p.tapes[c.token]=filled(self.t)
        self.assertEqual(p.coverage(self.t,True),(False,0,0))
        p.evaluate([event(self.t)],self.t)
        self.assertEqual(p.coverage(self.t,True),(True,1,1))
        self.assertEqual(p.coverage(self.t+16,True),(False,0,0))
        self.assertEqual(p.coverage(self.t,False),(False,0,0))
    def test_ui_gate_and_no_private_option_fields(self):
        node=next(n for n in ast.parse(Path(__file__).with_name('fin1.py').read_text()).body if isinstance(n,ast.FunctionDef) and n.name=='_render_first_candle_momentum')
        class St:
            def __init__(self):self.session_state={};self.messages=[];self.render=[];self.tables=[]
            def fragment(self,**kw):return lambda f:f
            def expander(self,*a,**kw):return nullcontext()
            def radio(self,*a,**kw):return 'All'
            def subheader(self,m):self.messages.append(m)
            def caption(self,m):self.messages.append(m)
            def info(self,m):self.messages.append(m)
            def warning(self,m):self.messages.append(m)
            def success(self,m):self.messages.append(m)
            def markdown(self,m,**kw):self.render.append(m)
            def dataframe(self,m,**kw):self.tables.append(m)
        st=St();feed=SimpleNamespace(momentum_connected=lambda:True,is_market_open=lambda:True)
        ns={'st':st,'live_feed':feed,'pd':pd,'_verified_private_admin':lambda:False,'_verified_live_research':lambda k:False}
        exec(compile(ast.Module(body=[node],type_ignores=[]),'option-ui','exec'),ns)
        from first_candle_momentum import MONITOR
        from option_momentum import PILOT
        with patch('time.time',return_value=self.t),patch.object(MONITOR,'snapshot',return_value=([],1)),patch.object(MONITOR,'window_snapshot',return_value=[cash()]),patch.object(PILOT,'snapshot',return_value=('PRIVATE STATUS',[options()])) as sp,patch.object(PILOT,'coverage',return_value=(True,1,1)):
            ns['_render_first_candle_momentum']((T,),module_key='fno_index');sp.assert_not_called()
            ns['_verified_live_research']=lambda k:True
            ns['_render_first_candle_momentum']((T,),module_key='fno_index');sp.assert_called_once()
            self.assertTrue(any('Last traded premium' in x for x in st.render))
            self.assertFalse(st.tables);self.assertNotIn('PRIVATE STATUS',' '.join(st.messages));self.assertNotIn('SECRET',' '.join(st.render))
            feed.momentum_connected=lambda:False
            st.render.clear()
            ns['_render_first_candle_momentum']((T,),module_key='fno_index')
            self.assertFalse(st.render)
if __name__=='__main__':main()
