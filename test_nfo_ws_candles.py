"""Synthetic packets only; no live/real-price claims."""
import unittest
from datetime import date
from unittest.mock import patch
import pandas as pd
from option_momentum import Contract
from nfo_ws_candles import Collector, reference_plan, COLS, enabled

DAY=date(2026,12,28)
def t(hms):return pd.Timestamp(f"{DAY} {hms}",tz="Asia/Kolkata").timestamp()
def stamp(hms):return pd.Timestamp(f"{DAY} {hms}",tz="Asia/Kolkata")
def c(strike=1020,kind="CE",token="1",ticker="TEST.NS"):
    return Contract(ticker,token,f"{ticker}JAN27{strike}{kind}",date(2027,1,28),strike,kind,500)
def packet(tr,ex,p,v,q,token="1",segment=2,mode=3):
    return dict(exchange_type=segment,subscription_mode=mode,token=token,
                exchange_timestamp=int(ex*1000),last_traded_timestamp=int(tr*1000),
                last_traded_price=p,volume_trade_for_the_day=v,last_traded_quantity=q)

class ShadowTests(unittest.TestCase):
    def make(self,registered=None):
        x=Collector();x.register([c()],DAY,t("09:14:55") if registered is None else registered)
        return x

    def step(self,x,when,p,v,q=10):
        return x.ingest(packet(when,when,p,v,q),when)

    def continuous(self,x,stop=305,skip=()):
        start=t("09:15:00")
        for i,sec in enumerate(range(0,stop,15)):
            if sec in skip:continue
            self.step(x,start+sec,1000+i*5,(i+1)*10)

    def test_complete_open_candle_and_no_lookahead(self):
        x=self.make();self.continuous(x,300)
        self.assertTrue(x.frame(c(),stamp("09:20:00")).empty)
        self.step(x,t("09:20:00"),1100,210)
        d=x.frame(c(),stamp("09:20:00"))
        self.assertEqual(d.index[-1],stamp("09:15:00"))
        self.assertEqual(list(d.iloc[-1]),[10,10.95,10,10.95,200])
        self.assertTrue(x.frame(c(),stamp("09:19:59")).empty)

    def test_duplicate_quote_not_double_counted(self):
        x=self.make();self.continuous(x,300)
        ex=t("09:20:00");trade=t("09:19:45")
        x.ingest(packet(trade,ex,1095,200,10),ex)
        self.assertEqual(x.frame(c(),stamp("09:20:00")).iloc[-1].Volume,200)

    def test_coalesced_trade_and_gap_invalidates(self):
        x=self.make();self.continuous(x,305,skip=(60,))
        self.assertTrue(x.frame(c(),stamp("09:20:00")).empty)
        x=self.make();self.continuous(x,305,skip=(60,75,90))
        self.assertTrue(x.frame(c(),stamp("09:20:00")).empty)

    def test_late_join_and_restart(self):
        x=self.make(t("09:15:30"));self.continuous(x,305)
        self.assertTrue(x.frame(c(),stamp("09:20:00")).empty)
        x=self.make();start=t("09:15:00")
        for i,sec in enumerate(range(0,300,15)):
            self.step(x,start+sec,1000+i*5,(i+1)*10)
            if sec==120:x.disconnect(start+sec)
        self.step(x,start+300,1100,210)
        self.assertTrue(x.frame(c(),stamp("09:20:00")).empty)

    def test_fresh_complete_next_candle_after_late_join(self):
        x=self.make(t("09:16:00"));self.continuous(x,605)
        d=x.frame(c(),stamp("09:25:00"))
        self.assertEqual(list(d.index),[stamp("09:20:00")])
        self.assertEqual(d.Volume.iloc[-1],200)

    def test_wrong_segment_mode_token_expiry_and_stale(self):
        x=self.make();now=t("09:15:00")
        for kwargs in (dict(segment=1),dict(mode=1),dict(token="2")):
            self.assertFalse(x.ingest(packet(now,now,1000,10,10,**kwargs),now))
        self.assertFalse(x.ingest(packet(now,now,1000,10,10),now+60))
        self.assertTrue(x.frame(c(strike=1050),stamp("09:20:00")).empty)
        self.assertEqual(x.status(now)["received"],0)

    def test_volume_reset_and_time_reversal(self):
        x=self.make();self.continuous(x,305)
        now=t("09:20:01")
        self.assertFalse(x.ingest(packet(t("09:19:00"),now,900,3,3),now))
        self.assertTrue(x.frame(c(),stamp("09:20:00")).empty)

    def test_holiday_and_contract_plan(self):
        x=Collector();x.register([c()],date(2026,12,25),t("09:14:55"))
        self.assertEqual(x.status(t("09:15:00"))["contracts"],0)
        daily=pd.DataFrame([dict(Symbol="TEST.NS",Session="2026-12-24",Close=1000)])
        catalog={"TEST.NS":[c(),c(980,"PE","2"),c(1050,"CE","3"),c(950,"PE","4")]}
        self.assertEqual([z.token for z in reference_plan(daily,catalog,["TEST.NS"],stamp("09:15:00"))],["1","2"])
        daily.loc[0,"Session"]="2026-12-23"
        self.assertEqual(reference_plan(daily,catalog,["TEST.NS"],stamp("09:15:00")),[])

    def test_shadow_scope_is_optional_and_never_expands_universe(self):
        daily=pd.DataFrame([dict(Symbol="TEST.NS",Session="2026-12-24",Close=1000),
                            dict(Symbol="OTHER.NS",Session="2026-12-24",Close=1000)])
        catalog={"TEST.NS":[c()], "OTHER.NS":[c(token="9",ticker="OTHER.NS")]}
        allowed=list(catalog)
        with patch.dict("os.environ",{"IMT_NFO_WS_SHADOW_SYMBOLS":"TEST,NOTALLOWED"}):
            self.assertEqual([z.token for z in reference_plan(daily,catalog,allowed,stamp("09:15:00"))],["1"])
        with patch.dict("os.environ",{"IMT_NFO_WS_SHADOW_SYMBOLS":""}):
            self.assertEqual({z.token for z in reference_plan(daily,catalog,allowed,stamp("09:15:00"))},{"1","9"})

    def test_preopen_master_warmup(self):
        from premium_candle_rank import PremiumCandleWorker
        from unittest.mock import Mock
        import sys
        worker=PremiumCandleWorker()
        with patch.dict("os.environ",{"IMT_NFO_WS_SHADOW":"1"}),patch.object(worker,"_catalog",return_value={"TEST.NS":[c()]}) as loader:
            worker._shadow_step(Mock(),Mock(),["TEST.NS"],None,stamp("09:05:00"))
            loader.assert_called_once()
            # No socket subscription at warm-up; before the warm-up window no load.
            worker.shadow_last=0
            worker._shadow_step(Mock(),Mock(),["TEST.NS"],None,stamp("09:04:59"))
            loader.assert_called_once()

    def test_broker_comparison_no_duplicates_no_replacement(self):
        x=self.make();self.continuous(x,605)
        d=x.frame(c(),stamp("09:25:00"));history=d.copy()
        history.iloc[-1,1]+=1
        x.compare_history(c(),history,stamp("09:25:00"))
        x.compare_history(c(),history,stamp("09:25:00"))
        status=x.status(t("09:25:00"))
        self.assertEqual((status["broker_matches"],status["broker_mismatches"]),(1,1))
        self.assertEqual(d.iloc[-1,1]+1,history.iloc[-1,1])

    def test_disabled_by_default(self):
        with patch.dict("os.environ",{},clear=True):self.assertFalse(enabled())
        with patch.dict("os.environ",{"IMT_NFO_WS_SHADOW":"1"}):self.assertTrue(enabled())

    def test_shadow_subscription_integration(self):
        import sys
        from types import SimpleNamespace
        with patch.dict(sys.modules,{"angel_data":SimpleNamespace(_token_for=lambda t:(t,"1"),is_enabled=lambda:False)}):
            import live_feed
        from unittest.mock import Mock
        from nfo_ws_candles import Collector
        feed=live_feed._Feed();feed.connected=True;feed.mode="websocket";feed.sws=Mock()
        feed.subs={str(i):("CASH",str(i)) for i in range(170)}
        collector=Collector()
        with patch.object(live_feed,"SHADOW",collector),patch.object(live_feed.PILOT,"register"),patch.object(live_feed,"shadow_enabled",return_value=True),patch.object(live_feed._time,"time",return_value=t("09:14:55")):
            self.assertEqual(len(feed.subscribe_options([c(token="1")],DAY)),1)
            source=[c(token=str(i+1)) for i in range(340)]
            self.assertEqual(len(feed.subscribe_options(source,DAY,shadow=True)),340)
            self.assertEqual(len(feed.nfo_tokens),340)
            self.assertEqual(len(feed.nfo_pilot_tokens),1)
            self.assertEqual(len(feed.nfo_shadow_tokens),340)
            self.assertLessEqual(max(len(call.args[2][0]["tokens"]) for call in feed.sws.subscribe.call_args_list),50)
            self.assertEqual(collector.status(t("09:14:55"))["contracts"],340)
        with patch.object(live_feed,"shadow_enabled",return_value=False):
            self.assertEqual(feed.subscribe_options([c(token="999")],DAY,shadow=True),[])

    def test_last_session_bucket(self):
        x=self.make(t("15:24:30"));start=t("15:24:30")
        for i,sec in enumerate(range(0,330,15)):
            self.step(x,start+sec,1000+i,(i+1)*10)
        ex=t("15:30:00");trade=t("15:29:45")
        x.ingest(packet(trade,ex,1021,220,10),ex)
        d=x.frame(c(),stamp("15:30:00"))
        self.assertEqual(d.index[-1],stamp("15:25:00"))
        self.assertEqual(d.iloc[-1].Volume,200)

if __name__=="__main__":unittest.main()
