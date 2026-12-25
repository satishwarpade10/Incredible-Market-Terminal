"""Offline stock-option pilot tests. Synthetic quotes, no broker calls."""
import unittest
from datetime import date
from unittest.mock import patch
from types import SimpleNamespace
from option_momentum import (Contract, contract_from_record, build_catalog, near_contracts, Quote,
    decode_quote, Tape, OptionResearch, MAX_TOKENS)
from test_first_candle import ts
D=date(2026,12,24); T="INDUSINDBK.NS"
def rec(token=1,kind='CE',strike=1020,expiry='28JAN2027',symbol=None):
    return dict(token=str(token),name='INDUSINDBK',instrumenttype='OPTSTK',exch_seg='NFO',
                expiry=expiry,strike=str(strike*100),lotsize='500',
                symbol=symbol or f'INDUSINDBK{expiry[:5]}{expiry[-2:]}{strike}{kind}')
def contract(token=1,kind='CE',strike=1020,ticker=T):
    return Contract(ticker,str(token),f'{ticker}{strike}{kind}',date(2027,1,28),strike,kind,500)
def quote(t,p=10,vol=100,spread=.10,oi=500):
    return Quote(t,t,t,p,p-spread/2,p+spread/2,vol,oi)
def packet(t,p=10,vol=100,token='1',mode=3,segment=2,swapped=False):
    b=[dict(flag=1,price=int(round((p-.05)*100)),quantity=100)]
    a=[dict(flag=0,price=int(round((p+.05)*100)),quantity=100)]
    if swapped:b,a=a,b
    return dict(exchange_type=segment,subscription_mode=mode,token=token,
        exchange_timestamp=int(t*1000),last_traded_timestamp=int(t*1000),
        last_traded_price=int(round(p*100)),volume_trade_for_the_day=vol,open_interest=500,
        best_5_buy_data=b,best_5_sell_data=a)
def filled(t):
    tape=Tape()
    for i,p in enumerate((10,10.1,10.2,10.4)):tape.ingest(quote(t-60+i*20,p,100+i*10))
    return tape
def event(t,side=1,stage='Fresh',price=1020):
    return dict(ticker=T,detected=t,side=side,stage=stage,price=price,fresh_until=t+239,priority=80)

class OptionTests(unittest.TestCase):
    def setUp(self):self.t=ts('11:01:01')
    def test_instruments_units_expiry_and_type(self):
        c=contract_from_record(rec(),{T},D)
        self.assertEqual((c.strike,c.kind,c.lot,c.expiry),(1020,'CE',500,date(2027,1,28)))
        bad=rec();bad['strike']='1020'
        self.assertIsNone(contract_from_record(bad,{T},D))
        self.assertIsNone(contract_from_record(rec(expiry='24DEC2026'),{T},D))
        self.assertIsNone(contract_from_record(rec(expiry='25DEC2026'),{T},D))
        bad=rec();bad['exch_seg']='NSE'
        self.assertIsNone(contract_from_record(bad,{T},D))
        self.assertIsNone(contract_from_record(rec(),{'OTHER.NS'},D))
    def test_catalog_nearest_eligible_and_deduplication(self):
        got=build_catalog([rec(1,expiry='28JAN2027'),rec(2,expiry='25FEB2027'),rec(3,kind='PE'),rec(1)],{T},D)
        self.assertEqual({c.token for c in got[T]},{'1','3'})
        got=build_catalog([rec(1),rec(1,kind='PE')],{T},D)
        self.assertEqual(got[T],())
    def test_atm_and_near_itm_both_sides(self):
        vals=[contract(i,kind,k) for i,(kind,k) in enumerate([('CE',1000),('CE',1020),('CE',1040),('PE',1000),('PE',1020),('PE',1040),('CE',1200)],1)]
        self.assertEqual([c.strike for c in near_contracts(vals,1020,'CE')],[1020,1000])
        self.assertEqual([c.strike for c in near_contracts(vals,1020,'PE')],[1020,1040])
        self.assertEqual(near_contracts(vals,500,'CE'),[])
    def test_quote_routing_flags_and_freshness(self):
        t=self.t;q=decode_quote(packet(t),t)
        self.assertAlmostEqual(q.mid,10);self.assertAlmostEqual(q.spread,1);self.assertEqual(q.oi,500)
        self.assertEqual(q,decode_quote(packet(t,swapped=True),t))
        for p,now in [(packet(t,segment=1),t),(packet(t,mode=1),t),(packet(t),t+16),(packet(t+1),t)]:
            self.assertIsNone(decode_quote(p,now))
        p=packet(t);p['best_5_buy_data'][0].pop('flag')
        self.assertIsNone(decode_quote(p,t))
        p=packet(t);p['best_5_buy_data'][0]['price']=1100
        self.assertIsNone(decode_quote(p,t))
    def test_fresh_confirmed_premium(self):
        tape=filled(self.t);r=tape.confirmation(self.t)
        self.assertIsNotNone(r);self.assertAlmostEqual(r['mid_change'],4);self.assertEqual(r['volume_change'],30)
    def test_no_quote_only_duplicate_or_stale_signal(self):
        t=self.t;tape=Tape()
        for i in range(4):tape.ingest(quote(t-60+i*20,10+i*.2,100))
        self.assertIsNone(tape.confirmation(t))
        self.assertIsNone(filled(t).confirmation(t+16))
        self.assertIsNone(filled(t).confirmation(t-1))
    def test_spread_cost_and_continuity(self):
        t=self.t;tape=filled(t)
        tape.ingest(quote(t+1,10.4,150,spread=1))
        self.assertIsNone(tape.confirmation(t+1))
        tape=Tape();tape.ingest(quote(t-60));tape.ingest(quote(t,11,200))
        self.assertIsNone(tape.confirmation(t))
        tape=filled(t);tape.ingest(None);self.assertIsNone(tape.confirmation(t))
    def test_no_premium_edge_inside_spread(self):
        t=self.t;tape=Tape()
        for i,p in enumerate((10,10.01,10.02,10.03)):tape.ingest(quote(t-60+i*20,p,100+i))
        self.assertIsNone(tape.confirmation(t))
    def test_research_lifecycle_and_fixed_contract(self):
        t=self.t;c=contract();p=OptionResearch();p.new_day(D);p.catalog={T:(c,)};p.register([c]);p.tapes[c.token]=filled(t)
        e=event(t);p.evaluate([e],t)
        status,rows=p.snapshot(t,True)
        self.assertEqual(rows[0]['Status'],'Premium confirmed (research)')
        self.assertEqual(rows[0]['Contract'],c.symbol)
        p.tapes[c.token].ingest(quote(t+5,9.8,200));p.evaluate([e],t+5)
        self.assertEqual(p.snapshot(t+5,True)[1][0]['Status'],'Premium weakening review')
        self.assertEqual(p.snapshot(t+5,False)[1],[])
    def test_no_confirmation_after_cash_freshness(self):
        t=self.t;p=OptionResearch();p.new_day(D);c=contract();p.catalog={T:(c,)};p.register([c]);p.evaluate([event(t)],t)
        p.tapes[c.token]=filled(t+240);p.evaluate([event(t)],t+240)
        self.assertEqual(p.snapshot(t+240,True)[1][0]['Status'],'No timely option confirmation')
        self.assertIsNone(p.snapshot(t+240,True)[1][0]['Contract'])
    def test_data_interruption_and_cash_milestone(self):
        for stage,expected in [('Fresh','Option quote interrupted'),('Milestone reached','Cash Milestone reached')]:
            t=self.t;p=OptionResearch();p.new_day(D);c=contract();p.catalog={T:(c,)};p.register([c]);p.tapes[c.token]=filled(t);p.evaluate([event(t)],t)
            p.evaluate([event(t,stage=stage)],t+16)
            self.assertEqual(p.snapshot(t+16,True)[1][0]['Status'],expected)
    def test_reconnect_keeps_budget_and_invalidates_quote(self):
        p=OptionResearch();p.new_day(D);c=contract();p.register([c]);p.tapes[c.token]=filled(self.t)
        p.reset_feed()
        self.assertIn(c.token,p.contracts);self.assertFalse(p.tapes)
        self.assertEqual(p.snapshot(self.t,True)[1],[])
    def test_earlier_and_later_window_capacity(self):
        p=OptionResearch();p.new_day(D)
        seeds=[]
        for i in range(20):
            ticker=f"S{i}.NS";seeds.append((ticker,1020))
            p.catalog[ticker]=(contract(i*2+1,'CE',1020,ticker),contract(i*2+2,'PE',1020,ticker))
        morning=p.wanted(seeds,[],ts('09:20'))
        self.assertLessEqual(len(morning),12)
        p.register(morning)
        # Six morning securities use 12, leave capacity for later windows.
        self.assertEqual(len(p.contracts),12)
        self.assertFalse(p.wanted(seeds[6:],[],ts('09:30')))
        noon=p.wanted(seeds[6:],[],ts('11:05'));self.assertTrue(noon)
        p.register(noon)
        late=p.wanted(seeds[12:],[],ts('13:05'));self.assertTrue(late)
        p.register(late);self.assertLessEqual(len(p.contracts),MAX_TOKENS)
    def test_peer_context_seeds_do_not_require_option_quote(self):
        from first_candle_momentum import Monitor
        from test_first_candle import do_signal,T as CT
        m=Monitor();m.configure([CT]);t=ts('11:00')
        self.assertTrue(do_signal(m,t))
        seeds,events=m.option_inputs(t+61)
        self.assertEqual(seeds[0][0],CT);self.assertEqual(events[0]['stage'],'Fresh')
        self.assertEqual(m.option_inputs(t+80),([],[]))
    def test_live_feed_cash_collision_and_subscription_cap(self):
        import sys
        from unittest.mock import Mock
        with patch.dict(sys.modules,{'angel_data':SimpleNamespace(_token_for=lambda t:(t,'1'),is_enabled=lambda:False)}):
            import live_feed
            feed=live_feed._Feed();feed.connected=True;feed.mode="websocket";feed.sws=Mock();feed.by_token['1']=T
            # Segment type 2 cannot update cash quote even if token ID collides.
            with patch.object(live_feed.PILOT,'ingest') as ingest,patch.object(live_feed._time,'time',return_value=self.t):
                feed._on_data(None,packet(self.t,token='1'));ingest.assert_called_once()
                self.assertEqual(feed.quotes,{})
            with patch.object(live_feed.PILOT,'register') as registered:
                accepted=feed.subscribe_options([contract(i+1) for i in range(70)],D)
                self.assertEqual(len(accepted),48);registered.assert_called_once()
                self.assertEqual(feed.sws.subscribe.call_args.args[2][0]['exchangeType'],2)
                self.assertEqual(feed.subscribe_options([contract(100)],D),[])
                feed.nfo_resubscribe=True
                self.assertEqual(feed.subscribe_options([],D),[])
                self.assertEqual(len(feed.sws.subscribe.call_args.args[2][0]['tokens']),48)
                self.assertFalse(feed.nfo_resubscribe)
                self.assertEqual(feed.viewer_symbols,set())
                self.assertEqual(feed.by_token,{'1':T})
if __name__=='__main__':unittest.main()
