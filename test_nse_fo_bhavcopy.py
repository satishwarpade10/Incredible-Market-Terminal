"""Synthetic archives only: no claim of real exchange access or price data."""
import os
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch, Mock
import zipfile
import pandas as pd
import nse_fo_bhavcopy as a
import premium_candle_rank as p
import nse_calendar as n
from option_momentum import Contract

DAY=n.as_ist("2026-12-24 15:30")
NOW=n.as_ist("2026-12-27 02:00")
C=Contract("UBL.NS","123","UBL28JAN271225PE",date(2027,1,28),1225.0,"PE",500)
BASE=dict(Sgmt="FO",Src="NSE",FinInstrmTp="STO",FinInstrmId="123",TckrSymb="UBL",
          XpryDt="2027-01-28",StrkPric="1225.00",OptnTp="PE",OpnPric="10",
          HghPric="10.5",LwPric="9.5",ClsPric="10.2",TtlTradgVol="100",NewBrdLotQty="500")

def write(directory,day,changes=None,duplicate=False,inner=None):
    row=dict(BASE,TradDt=str(day),BizDt=str(day))
    row.update(changes or {})
    file=Path(directory)/a.archive_name(day)
    with zipfile.ZipFile(file,"w",compression=zipfile.ZIP_DEFLATED) as z:
        z.writestr(inner or file.name[:-4],pd.DataFrame([row]*(2 if duplicate else 1)).to_csv(index=False))
    return file

def dates(count=12):
    out=[];d=DAY.date()
    while len(out)<count:
        if n.session(d):out.append(d)
        d-=n.DAY
    return out

def make_reports(directory,count=12,weak=False):
    for i,d in enumerate(dates(count)):
        write(directory,d,{"OpnPric":"10","HghPric":"13.1","LwPric":"9.9","ClsPric":"10.3" if weak else "13","TtlTradgVol":"400"} if i==0 else None)

class TestArchive(TestCase):
    def test_holiday_and_exact_contract_history(self):
        with TemporaryDirectory() as td:
            make_reports(td)
            frame, status=a.history(td,C,DAY,NOW)
            self.assertEqual(len(frame),12)
            self.assertEqual(frame.index[-1],DAY.normalize())
            self.assertEqual(frame.iloc[-1].Close,13)
            self.assertTrue(status.startswith("ok"))
            self.assertIsNotNone(p.observation(frame,C,1252.2,"1d",DAY))
            self.assertTrue(all(d.weekday()<5 for d in frame.index))
            self.assertEqual(frame.attrs["source"],"nse_fo_final_udiff")
    def test_asof_and_non_session(self):
        with TemporaryDirectory() as td:
            make_reports(td)
            self.assertIsNone(a.history(td,C,DAY,DAY+pd.Timedelta(minutes=14))[0])
            self.assertIsNone(a.history(td,C,DAY+pd.Timedelta(days=1),NOW)[0])
            self.assertIsNone(a.history(td,C,DAY-pd.Timedelta(minutes=1),NOW)[0])
    def test_never_fill_missing_prior_or_wrong_contract(self):
        with TemporaryDirectory() as td:
            make_reports(td)
            (Path(td)/a.archive_name(dates()[2])).unlink()
            self.assertIsNone(a.history(td,C,DAY,NOW)[0])
            write(td,dates()[2],{"StrkPric":"1200"})
            self.assertIsNone(a.history(td,C,DAY,NOW)[0])
    def test_strict_report_and_bad_bars(self):
        with TemporaryDirectory() as td:
            for fields in ({"TradDt":"2026-12-23"},{"BizDt":"2026-12-23"},{"Sgmt":"CM"},
                           {"FinInstrmTp":"IDO"},{"TckrSymb":"OTHER"},{"OptnTp":"CE"},
                           {"FinInstrmId":"124"},{"XpryDt":"2027-02-25"},{"NewBrdLotQty":"250"},
                           {"TtlTradgVol":"0"},{"LwPric":"11"},{"OpnPric":"nan"},{"ClsPric":"0"}):
                with self.subTest(fields=fields):
                    path=write(td,DAY.date(),fields)
                    self.assertIsNone(a._row(path,DAY.date(),C)[0])
            path=write(td,DAY.date(),duplicate=True)
            self.assertIsNone(a._row(path,DAY.date(),C)[0])
            path=write(td,DAY.date(),inner="other.csv")
            self.assertIsNone(a._row(path,DAY.date(),C)[0])
    def test_completed_week_month_no_partial_or_roll(self):
        with TemporaryDirectory() as td:
            make_reports(td,30); frame,_=a.history(td,C,DAY,NOW)
            weeks=a.completed_periods(frame,"1w",NOW,C)
            self.assertEqual(weeks.index[-1],DAY)
            self.assertEqual(weeks.iloc[-1].Volume,700)
            damaged=frame.drop(pd.Timestamp("2026-12-22",tz=n.IST))
            self.assertNotIn(DAY,a.completed_periods(damaged,"1w",NOW,C).index)
            self.assertNotIn(DAY,a.completed_periods(frame,"1mo",NOW,C).index)
            self.assertTrue(a.completed_periods(frame,"1w",NOW,Contract(C.ticker,"999",C.symbol,C.expiry,C.strike,C.kind,C.lot)).empty)
    def test_weak_archive_is_not_a_signal(self):
        with TemporaryDirectory() as td:
            make_reports(td,weak=True);frame,_=a.history(td,C,DAY,NOW)
            self.assertIsNone(p.observation(frame,C,1252.2,"1d",DAY))
    def test_fallback_off_shadow_rank_and_complete_broker(self):
        with TemporaryDirectory() as td:
            make_reports(td);frame,_=a.history(td,C,DAY,NOW)
            with patch.dict(os.environ,{"IMT_NSE_FO_BHAVCOPY_MODE":"off","IMT_NSE_FO_BHAVCOPY_DIR":td}),patch.object(a.ARCHIVE,"request") as f:
                self.assertEqual(a.resolve(C,DAY,NOW,None,False),(None,"off",False));f.assert_not_called()
            with patch.dict(os.environ,{"IMT_NSE_FO_BHAVCOPY_MODE":"shadow","IMT_NSE_FO_BHAVCOPY_DIR":td}),patch.object(a.ARCHIVE,"request",return_value=(frame,"ok")):
                self.assertFalse(a.resolve(C,DAY,NOW,None,False)[2])
            with patch.dict(os.environ,{"IMT_NSE_FO_BHAVCOPY_MODE":"rank","IMT_NSE_FO_BHAVCOPY_DIR":td}),patch.object(a.ARCHIVE,"request",return_value=(frame,"ok")):
                result,_,used=a.resolve(C,DAY,NOW,None,False);self.assertTrue(used);self.assertEqual(len(result),12)
                weak=frame.copy();weak.iloc[-1,3]=10.3
                result,_,used=a.resolve(C,DAY,NOW,weak,True);self.assertIs(result,weak);self.assertFalse(used)
                self.assertFalse(a.resolve(C,DAY,NOW,weak.tail(1),False)[2])
                self.assertTrue(a.resolve(C,DAY,NOW,frame.tail(1),False)[2])
    def test_async_reader_nonblocking_and_cached(self):
        q=a.ArchiveQueue(reader=Mock(return_value=(None,"report_missing")),ttl=0)
        try:
            self.assertEqual(q.request("/unused",C,DAY,NOW)[1],"archive_pending")
            next(iter(q.jobs.values()))[0].result(timeout=3)
            self.assertEqual(q.request("/unused",C,DAY,NOW)[1],"report_missing")
            self.assertEqual(q.request("/unused",C,DAY,NOW)[1],"archive_pending")
        finally:
            q.pool.shutdown(wait=True)

    def test_download_is_opt_in_and_no_overwrite(self):
        with TemporaryDirectory() as td:
            with patch.dict(os.environ,{"IMT_NSE_FO_BHAVCOPY_MODE":"off","IMT_NSE_FO_BHAVCOPY_DIR":td,"IMT_NSE_FO_BHAVCOPY_FETCH":"1"}),patch.object(a,"_open") as get:
                self.assertFalse(a.acquire_archive(td,DAY.date()).exists());get.assert_not_called()
            with TemporaryDirectory() as source:
                raw=write(source,DAY.date()).read_bytes()
                response=Mock(status=200,headers={"Content-Length":str(len(raw))})
                response.__enter__=Mock(return_value=response);response.__exit__=Mock(return_value=False)
                response.read.side_effect=[raw,b""]
                with patch.dict(os.environ,{"IMT_NSE_FO_BHAVCOPY_MODE":"shadow","IMT_NSE_FO_BHAVCOPY_DIR":td,"IMT_NSE_FO_BHAVCOPY_FETCH":"1"}),patch.object(a,"_open",return_value=response) as get:
                    path=a.acquire_archive(td,DAY.date())
                    self.assertEqual(path.read_bytes(),raw)
                    self.assertEqual(get.call_count,1)
                    self.assertTrue(get.call_args.args[0].startswith("https://nsearchives.nseindia.com/content/fo/"))
                    self.assertEqual(a.acquire_archive(td,DAY.date()).read_bytes(),raw); self.assertEqual(get.call_count,1)
    def test_download_denial_stops_without_retry(self):
        with TemporaryDirectory() as td,patch.object(a,"_fetch_denied",False):
            response=Mock(status=403);response.__enter__=Mock(return_value=response);response.__exit__=Mock(return_value=False)
            with patch.dict(os.environ,{"IMT_NSE_FO_BHAVCOPY_MODE":"shadow","IMT_NSE_FO_BHAVCOPY_DIR":td,"IMT_NSE_FO_BHAVCOPY_FETCH":"1"}),patch.object(a,"_open",return_value=response) as get:
                self.assertFalse(a.acquire_archive(td,DAY.date()).exists());self.assertEqual(get.call_count,1)
                self.assertFalse(a.acquire_archive(td,DAY.date()).exists());self.assertEqual(get.call_count,1)

    def test_real_worker_gate_with_fallback_fixture(self):
        from test_premium_candle_rank import cash_frame,row
        from types import SimpleNamespace
        import threading
        with TemporaryDirectory() as td:
            make_reports(td)
            frame,_=a.history(td,C,DAY,NOW)
            daily=cash_frame(DAY,[row(C.ticker,close=1219.7,prev=1252.2,prevday="2026-12-23",direction="SHORT")])
            pilot=SimpleNamespace(lock=threading.RLock(),day=DAY.date(),catalog={C.ticker:[C]})
            for mode,expected in (("off",[]),("shadow",[]),("rank",["UBL"])):
                with self.subTest(mode=mode),patch.dict(os.environ,{"IMT_NSE_FO_BHAVCOPY_MODE":mode,"IMT_NSE_FO_BHAVCOPY_DIR":td}),patch.object(a.ARCHIVE,"request",return_value=(frame,"ok")):
                    w=p.PremiumCandleWorker()
                    w.step(pilot,Mock(),[C.ticker],lambda tf:daily if tf=="1d" else None,Mock(return_value=None),threading.RLock(),NOW)
                    self.assertEqual(w.snapshot("1d",[C.ticker],NOW)[1].Stock.tolist(),expected)
