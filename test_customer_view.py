"""Regression tests: synthetic data; no access tokens or live market requests."""
import ast
from pathlib import Path
import unittest
import pandas as pd
from customer_view import PUBLIC_COLUMNS, project_shortlist, project_objective, project_historical, project_closed_cash_ranking, project_premium_stock_cards, cards_html

STAMP='24-Dec-2026 11:15 IST'
LATEST='LATEST AVAILABLE (NOT EXCHANGE-GUARANTEED LIVE)'
SECRET='PRIVATE ENGINE RULE'
def sample():
    frame=pd.DataFrame([
        dict(Ticker='INDUSINDBK.NS', Close=1016.1, PreviousCandleMove='+5.65 (+0.56%)', SignalCandleTimeIST=STAMP, MarketDataStatus=LATEST, Direction='SHORT'),
        dict(Ticker='ABC.NS', Close=200, PreviousCandleMove='-3.25 (-1.60%)', SignalCandleTimeIST=STAMP, MarketDataStatus='DELAYED/STALE', Direction='LONG')
    ])
    for field in ('PremiumTier','TechnicalScore','AccelerationMode','RelativeVolume20','EntryPattern','StopLoss','Target1R','TechnicalEvidence','BodyRatioPct','TierChecks'):
        frame[field]=SECRET
    frame.attrs={'private':SECRET}
    return frame

class CustomerViewTests(unittest.TestCase):
    def test_allowlist_order_and_metadata(self):
        df=sample(); view=project_shortlist(df)
        self.assertEqual(list(view),list(PUBLIC_COLUMNS))
        self.assertEqual(view.Stock.tolist(),['INDUSINDBK','ABC'])
        self.assertEqual(view.attrs,{})
        self.assertEqual(view.Rank.tolist(),[1,2])
        self.assertNotIn(SECRET,view.to_csv(index=False))
        self.assertIn('PremiumTier',df)
    def test_separate_closed_cash_ranking_checks_exact_boundary_and_status(self):
        df=sample();target=pd.Timestamp('2026-12-24 11:15',tz='Asia/Kolkata')
        df.attrs['imt_scheduler_boundary']=str(target)
        result=project_closed_cash_ranking(df,target)
        self.assertEqual(list(result),['Rank','Stock'])
        self.assertEqual(result.Stock.tolist(),['🟢 INDUSINDBK'])
        self.assertEqual(result.Rank.tolist(),[1]);self.assertNotIn(SECRET,result.to_csv(index=False))
        self.assertTrue(project_closed_cash_ranking(df,target+pd.Timedelta(minutes=5)).empty)
        df.loc[0,'SignalCandleTimeIST']='24-Dec-2026 11:10 IST'
        self.assertTrue(project_closed_cash_ranking(df,target).empty)
        df.loc[0,'SignalCandleTimeIST']=STAMP;df.attrs.clear()
        self.assertTrue(project_closed_cash_ranking(df,target).empty)
    def test_closed_rank_cards_preserve_order_exact_boundary_and_stock_values(self):
        df=sample();target=pd.Timestamp('2026-12-24 11:15',tz='Asia/Kolkata')
        df.attrs['imt_scheduler_boundary']=str(target)
        df.loc[1,'MarketDataStatus']=LATEST
        v=project_closed_cash_ranking(df,target,with_market_data=True)
        self.assertEqual(v.Rank.tolist(),[1,2])
        self.assertEqual(v.Stock.tolist(),['INDUSINDBK','ABC'])
        self.assertEqual(v['Candle move (%)'].tolist(),[.56,-1.60])
        card=cards_html(v)
        for text in ('#1 · INDUSINDBK','#2 · ABC','₹1,016.10','▲ +0.56%','▼ -1.60%',STAMP):
            self.assertIn(text,card)
        self.assertNotIn(SECRET,card)
        v=project_closed_cash_ranking(df,target+pd.Timedelta(minutes=5),with_market_data=True)
        self.assertTrue(v.empty)

    def test_premium_cards_use_only_current_cash_values_and_keep_rank(self):
        target=pd.Timestamp('2026-12-24 11:15',tz='Asia/Kolkata')
        ranked=pd.DataFrame([dict(Rank=1,Stock='ABC',Direction='SHORT',Premium=SECRET),
                             dict(Rank=2,Stock='INDUSINDBK',Direction='LONG',Premium=SECRET)])
        cash=pd.DataFrame([dict(Symbol='INDUSINDBK.NS',Session='2026-12-24',Close=1016,CandleOpen=1000,CashScore=SECRET),
                           dict(Symbol='ABC.NS',Session='2026-12-24',Close=195,CandleOpen=200,CashScore=SECRET)])
        cash.attrs['imt_scheduler_boundary']=str(target)
        v=project_premium_stock_cards(ranked,cash,target)
        self.assertEqual(list(v),list(PUBLIC_COLUMNS))
        self.assertEqual(v.Stock.tolist(),['ABC','INDUSINDBK'])
        self.assertEqual(v.Rank.tolist(),[1,2])
        self.assertEqual(v['Candle move (%)'].tolist(),[-2.5,1.6])
        self.assertEqual(v['Candle move (pts)'].tolist(),[-5,16])
        card=cards_html(v)
        self.assertIn('▼ -2.50%',card);self.assertIn('▲ +1.60%',card)
        self.assertNotIn(SECRET,card)
        self.assertNotIn('Premium',card)
        self.assertEqual(v.attrs,{})
        for c,t in [(cash,target+pd.Timedelta(minutes=5)),(None,target)]:
            missing=project_premium_stock_cards(ranked,c,t)
            self.assertEqual(missing.Rank.tolist(),[1,2])
            self.assertTrue(missing['Close (₹)'].isna().all())
            self.assertTrue(missing['Candle move (%)'].isna().all())
        legacy=cash.drop(columns='CandleOpen')
        missing=project_premium_stock_cards(ranked,legacy,target)
        self.assertEqual(missing['Close (₹)'].tolist(),[195,1016])
        self.assertTrue(missing['Candle move (%)'].isna().all())
        duplicate=pd.concat([cash,cash.iloc[[0]]],ignore_index=True)
        duplicate.attrs=cash.attrs
        self.assertTrue(pd.isna(project_premium_stock_cards(ranked,duplicate,target).iloc[1]['Close (₹)']))

    def test_actual_move_not_trade_direction(self):
        view=project_shortlist(sample())
        self.assertEqual(view['Candle move (%)'].tolist(),[0.56,-1.60])
        self.assertEqual(view['Candle move (pts)'].tolist(),[5.65,-3.25])
        html=cards_html(view)
        self.assertIn('▲ +0.56%',html);self.assertIn('▼ -1.60%',html)
        self.assertNotIn('SHORT',html);self.assertNotIn('LONG',html)
    def test_data_freshness(self):
        view=project_shortlist(sample())
        self.assertEqual(view['Data status'].tolist(),['Latest available','Delayed / older data'])
        self.assertEqual(view['Candle end (IST)'].tolist(),[STAMP,STAMP])
    def test_missing_data_not_fabricated(self):
        df=sample();df.loc[0,'SignalCandleTimeIST']=SECRET
        df.loc[1,'MarketDataStatus']='UNAVAILABLE'
        view=project_shortlist(df)
        self.assertTrue(view['Close (₹)'].isna().all())
        self.assertTrue(view['Candle move (%)'].isna().all())
        self.assertEqual(view['Data status'].tolist(),['Unavailable','Unavailable'])
        self.assertNotIn(SECRET,cards_html(view))
    def test_snapshot_distinguishes_daily_price(self):
        df=sample().rename(columns={'Ticker':'Index Name'})
        df.loc[0,'Index Name']='NIFTY 50'
        df.loc[0,'SignalCandleTimeIST']='Unavailable'
        view=project_shortlist(df,snapshot=True)
        self.assertEqual(view.iloc[0]['Daily close (₹)'],1016.1)
        self.assertTrue(pd.isna(view.iloc[0]['Candle move (%)']))
        self.assertIn('Daily close',cards_html(view))
    def test_safe_symbols_and_markup(self):
        df=sample();df.loc[0,'Ticker']='<script>bad()</script>';df.loc[1,'Ticker']='=1+2'
        view=project_shortlist(df)
        self.assertEqual(view.Stock.tolist(),['Unavailable','Unavailable'])
        self.assertNotIn('<script>',cards_html(view))
        self.assertNotIn('=1+2',view.to_csv(index=False))
    def test_mobile_dark_and_no_private_fields(self):
        view=project_shortlist(sample())
        for dark in (False,True):
            html=cards_html(view,dark=dark)
            self.assertIn('@media(max-width:520px)',html)
            self.assertIn('grid-template-columns:1fr',html)
            self.assertIn('₹1,016.10',html)
            self.assertNotIn(SECRET,html)
            self.assertNotIn('RelativeVolume20',html)
    def test_objective_data_only(self):
        v=project_objective(pd.DataFrame([{'Symbol':'X.NS','Close':90,'Change (%)':2,'Candle end (IST)':STAMP,'Data status':'Latest completed candle','SMA 50':SECRET}]))
        self.assertEqual(v.iloc[0]['Close change (%)'],2)
        self.assertNotIn(SECRET,v.to_csv(index=False))
        self.assertIn('Close change',cards_html(v))
    def test_historical_projection(self):
        v=project_historical(pd.DataFrame([{'Symbol':'ABC.NS','Historical close':101,'Candle end (IST)':'2026-11-20 15:30:00+05:30','Classification':'Pattern detected','Tier':3,'Observed pattern':SECRET}]))
        self.assertEqual(v.iloc[0]['Observation'],'Pattern detected')
        self.assertEqual(v.iloc[0]['Candle end (IST)'],'20-Nov-2026 15:30 IST')
        self.assertNotIn('Tier',v.columns)
        self.assertNotIn(SECRET,v.to_csv(index=False))
    def test_rank_and_neutral_momentum_state(self):
        df=sample();df['AccelerationPriority']=[2,1];df['WatchOnly']=[0,1]
        df.loc[1,'MarketDataStatus']=LATEST
        view=project_shortlist(df)
        self.assertEqual(view.Observation.tolist(),['Momentum observed','Watching'])
        self.assertIn('#2 · ABC',cards_html(view.iloc[1:]))
        self.assertNotIn('AccelerationPriority',view.to_csv(index=False))
        df.loc[0,'DataAsOfIST']='24-Dec-2026 (forming)'
        self.assertTrue(pd.isna(project_shortlist(df).iloc[0]['Close (₹)']))
    def test_empty(self):
        self.assertTrue(project_shortlist(None).empty)
        self.assertEqual(list(project_shortlist(pd.DataFrame()).columns),list(PUBLIC_COLUMNS))
    def test_entitlements_and_render_route(self):
        source=ast.parse(Path(__file__).with_name('fin1.py').read_text())
        wanted={'_live_research_entitled','_render_subscriber_research_table','_subscriber_research_projection','_render_customer_cards','_render_scan_table'}
        nodes=[n for n in source.body if isinstance(n,ast.FunctionDef) and n.name in wanted]
        class St:
            def __init__(self):self.session_state={};self.html=[];self.csv=[];self.warnings=[]
            def warning(self,t):self.warnings.append(t)
            def caption(self,t):pass
            def markdown(self,t,**kw):self.html.append(t)
            def download_button(self,label,data,**kw):self.csv.append(data.decode())
        st=St()
        ns={'pd':pd,'st':st,'_verified_live_research':lambda module:False,'_verified_private_admin':lambda:False,'_scanner_display_df':lambda v:v}
        exec(compile(ast.Module(body=nodes,type_ignores=[]),'test-ui','exec'),ns)
        f=ns['_live_research_entitled']; now=pd.Timestamp('2026-12-26T00:00Z')
        self.assertFalse(f({},'fno_index',now))
        data={'subscriber_live_research_enabled':True,'subscriptions':{'fno_index':{'active':True,'expires_at':'2026-12-31T00:00Z'}}}
        self.assertTrue(f(data,'fno_index',now))
        self.assertFalse(f(data,'investment',now))
        self.assertFalse(f(data,'fno_index',pd.Timestamp('2027-01-01T00:00Z')))
        ns['_render_scan_table'](sample(),'test','fno_index')
        self.assertTrue(st.warnings);self.assertFalse(st.html or st.csv)
        ns['_verified_live_research']=lambda module:True
        ns['_render_scan_table'](sample(),'test','fno_index')
        self.assertEqual(len(st.html),1)
        self.assertEqual(len(st.csv),1)
        self.assertNotIn(SECRET,st.html[0]+st.csv[0])
        self.assertNotIn('EntryPattern',st.csv[0])

if __name__=='__main__':unittest.main()
