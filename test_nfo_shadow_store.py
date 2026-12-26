"""Synthetic storage and bounded research regressions, no market claims."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock,patch
from threading import Lock
import pandas as pd

from nfo_shadow_store import ResearchStore,COLS,valid_rows
from nfo_ws_candles import Collector
from premium_candle_rank import PremiumCandleWorker,MAX_PER_5M
from test_nfo_ws_candles import c,stamp,DAY,t

def frame(*rows):
    return pd.DataFrame([x[1] for x in rows],index=pd.DatetimeIndex([pd.Timestamp(x[0],tz="Asia/Kolkata") for x in rows]),columns=COLS)
A=(10,12,9,11,20)
B=(11,15,10,14,30)
START="2026-12-28 09:15"
NEXT="2026-12-28 09:20"

class StoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.path=Path(self.tmp.name)/"shadow.sqlite"
        self.s=ResearchStore(self.path)
    def tearDown(self):
        self.s.close();self.tmp.cleanup()

    def test_restart_and_broker_only_recovery(self):
        d=frame((START,A),(NEXT,B))
        self.s.broker(c(),"5m",d,stamp("09:25"),stamp("09:25:02"))
        self.s.close();self.s=ResearchStore(self.path)
        self.assertEqual(self.s.history(c(),"5m",stamp("09:25"),stamp("09:25:03")).values.tolist(),[list(A),list(B)])
        # A different strike with the same token never sees cached history.
        self.assertTrue(self.s.history(c(strike=1050),"5m",stamp("09:25"),stamp("09:25:03")).empty)

    def test_gap_repair_no_guess_and_no_future_rows(self):
        self.s.observed([(c(),frame((START,A)),())],stamp("09:25"),stamp("09:25:01"))
        self.assertTrue(self.s.history(c(),"5m",stamp("09:25"),stamp("09:25:02")).empty)
        d=frame((START,A),(NEXT,B))
        self.s.broker(c(),"5m",d,stamp("09:20"),stamp("09:20:01"))
        self.assertEqual(len(self.s.history(c(),"5m",stamp("09:25"),stamp("09:25:02"))),1)
        self.s.broker(c(),"5m",d,stamp("09:25"),stamp("09:26"))
        self.assertEqual(len(self.s.history(c(),"5m",stamp("09:25"),stamp("09:25:59"))),1)
        self.assertEqual(len(self.s.history(c(),"5m",stamp("09:25"),stamp("09:26:01"))),2)
        
    def test_broker_correction_not_retroactive_or_overwritten_by_observed(self):
        initial=frame((START,A))
        later=frame((START,B))
        self.s.broker(c(),"5m",initial,stamp("09:20"),stamp("09:20:01"))
        self.s.broker(c(),"5m",later,stamp("09:20"),stamp("09:21"))
        self.s.observed([(c(),initial,())],stamp("09:21"),stamp("09:21:01"))
        self.assertTrue(self.s.history(c(),"5m",stamp("09:20"),stamp("09:20:59")).empty)
        self.assertEqual(self.s.history(c(),"5m",stamp("09:20"),stamp("09:21:02")).values.tolist(),[list(B)])
        self.assertEqual(self.s.parity(DAY,stamp("09:21:02")),dict(observed=1,compared=1,matches=0,mismatches=1))

    def test_repeated_observation_does_not_change_first_known(self):
        d=frame((START,A))
        self.s.broker(c(),"5m",d,stamp("09:20"),stamp("09:20:01"))
        self.s.broker(c(),"5m",d,stamp("09:20"),stamp("09:23"))
        self.assertEqual(len(self.s.history(c(),"5m",stamp("09:20"),stamp("09:21"))),1)

    def test_invalidated_shadow_excluded_from_parity(self):
        d=frame((START,A))
        self.s.observed([(c(),d,())],stamp("09:20"),stamp("09:20:01"))
        self.s.broker(c(),"5m",d,stamp("09:20"),stamp("09:20:02"))
        self.assertEqual(self.s.parity(DAY,stamp("09:21"))["matches"],1)
        self.s.observed([(c(),frame(),(t("09:15"),))],stamp("09:21"),stamp("09:21:01"))
        self.assertEqual(self.s.parity(DAY,stamp("09:21:02"))["observed"],0)
        self.assertEqual(len(self.s.history(c(),"5m",stamp("09:20"),stamp("09:21:02"))),1)

    def test_invalid_holiday_duplicate_unaligned_and_partial_rows(self):
        bad=frame(("2026-12-25 09:15",A),(START,A),(START,B),
                  ("2026-12-28 09:16",A),("2026-12-28 09:20",(10,9,11,12,20)),
                  ("2026-12-28 09:25",B))
        self.assertEqual(self.s.broker(c(),"5m",bad,stamp("09:26"),stamp("09:26")),0)

    def test_daily_separate_from_intraday(self):
        d=frame((START,A))
        self.assertEqual(self.s.broker(c(),"1d",d,stamp("09:25"),stamp("09:25")),0)
        self.assertEqual(self.s.broker(c(),"1d",d,stamp("15:30"),stamp("15:45")),1)
        self.assertEqual(len(self.s.history(c(),"1d",stamp("15:30"),stamp("15:45"))),1)
        self.assertTrue(self.s.history(c(),"5m",stamp("15:30"),stamp("15:45")).empty)

    def test_same_slot_baselines_of_exact_contract(self):
        d=frame(("2026-12-21 09:15",A),("2026-12-22 09:15",A),
                ("2026-12-23 09:15",A),(START,B))
        self.s.broker(c(),"5m",d,stamp("09:20"),stamp("09:20:02"))
        from premium_candle_rank import _slot_history
        got=self.s.history(c(),"5m",stamp("09:20"),stamp("09:20:03"))
        self.assertEqual(len(_slot_history(got,"5m")),3)
        self.assertEqual(float(_slot_history(got,"5m").Volume.median()),20)

class SampleTests(unittest.TestCase):
    def test_one_scoped_request_shared_budget_and_disabled(self):
        w=PremiumCandleWorker(); fetch=Mock(return_value=None)
        with patch("nfo_ws_candles.SHADOW.contracts",return_value=[c(),c(token="2")]),patch.object(w,"_shadow_record"),patch.dict("os.environ",{"IMT_NFO_WS_SHADOW":"1","IMT_NFO_WS_SHADOW_SYMBOLS":"TEST"}):
            w._shadow_sample(fetch,Lock(),stamp("09:20:05"))
            w._shadow_sample(fetch,Lock(),stamp("09:20:40"))
            self.assertEqual(fetch.call_count,1);self.assertEqual(w.calls,1)
            w._shadow_sample(fetch,Lock(),stamp("09:25:10"))
            self.assertEqual(fetch.call_count,2)
            self.assertEqual(fetch.call_args.args[0].token,"2")
            w.calls=MAX_PER_5M
            w._shadow_sample(fetch,Lock(),stamp("09:30:05"))
            self.assertEqual(fetch.call_count,2)
        w.calls=0
        with patch.dict("os.environ",{"IMT_NFO_WS_SHADOW":"0","IMT_NFO_WS_SHADOW_SYMBOLS":"TEST"}):
            w._shadow_sample(fetch,Lock(),stamp("09:35:05"))
        self.assertEqual(fetch.call_count,2)

    def test_no_scope_no_new_provider_call(self):
        w=PremiumCandleWorker();fetch=Mock()
        with patch.dict("os.environ",{"IMT_NFO_WS_SHADOW":"1","IMT_NFO_WS_SHADOW_SYMBOLS":""}):
            w._shadow_sample(fetch,Lock(),stamp("09:20:05"))
        fetch.assert_not_called()
        
if __name__=="__main__":unittest.main()
