"""Authorized, local NSE F&O final UDiFF daily archives; no web scraping.

Never use stock prices, settlements, LTP, estimated volume, rolled strikes or
incomplete periods as option candles. Default off; independent research worker
keeps archive reads outside the cash scan lock. Synthetic tests are not data
availability or commercial-entitlement evidence.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path
import logging
import math
import os
import threading
import tempfile
import time
import zipfile
import urllib.request
import urllib.error
import pandas as pd
import nse_calendar as nse

LOG = logging.getLogger("imt.nse_fo_bhavcopy")
COLS = ["Open", "High", "Low", "Close", "Volume"]
FIELDS = ["TradDt", "BizDt", "Sgmt", "Src", "FinInstrmTp", "FinInstrmId",
          "TckrSymb", "XpryDt", "StrkPric", "OptnTp", "OpnPric", "HghPric",
          "LwPric", "ClsPric", "TtlTradgVol", "NewBrdLotQty"]
MAX_ZIP = 32 * 1024 * 1024
MAX_CSV = 128 * 1024 * 1024
MAX_DAYS = 45
MAX_BARS = 32
MIN_BARS = 9

def archive_name(day):
    return f"BhavCopy_NSE_FO_0_0_0_{day:%Y%m%d}_F_0000.csv.zip"

def mode():
    value = os.getenv("IMT_NSE_FO_BHAVCOPY_MODE", "off").strip().lower()
    return value if value in ("shadow", "rank") else "off"

def configured():
    return mode() != "off" and bool(os.getenv("IMT_NSE_FO_BHAVCOPY_DIR", "").strip())

def fetch_enabled():
    # Only configured by an operator whose data agreement allows automatic
    # downloads and local retention. Never circumvent access denials.
    return configured() and os.getenv("IMT_NSE_FO_BHAVCOPY_FETCH", "0") == "1"

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        return None

def _open(url):
    return urllib.request.build_opener(_NoRedirect()).open(url,timeout=12)

_fetch_denied = False
_fetch_pause_until = 0.0

def acquire_archive(directory, day):
    """Optional one bounded official-host download, no redirects or retries."""
    global _fetch_denied, _fetch_pause_until
    path=Path(directory) / archive_name(day)
    if (path.is_file() or not fetch_enabled() or not path.parent.is_dir()
            or _fetch_denied or time.monotonic() < _fetch_pause_until):
        return path
    url="https://nsearchives.nseindia.com/content/fo/" + path.name
    temp=None
    try:
        with _open(url) as response:
            if response.status != 200:
                LOG.warning("NSE archive fetch refused/unavailable date=%s status=%s",day,response.status)
                if response.status in (401,403): _fetch_denied=True
                elif response.status==429: _fetch_pause_until=time.monotonic()+3600
                return path
            if int(response.headers.get("Content-Length") or 0)>MAX_ZIP:
                return path
            with tempfile.NamedTemporaryFile(dir=directory,prefix=".nse-fo-",delete=False) as fh:
                temp=Path(fh.name); size=0; deadline=time.monotonic()+40
                for chunk in iter(lambda:response.read(65536),b""):
                    size+=len(chunk)
                    if size>MAX_ZIP or time.monotonic()>deadline: raise ValueError("archive transfer limit")
                    fh.write(chunk)
            with zipfile.ZipFile(temp) as z:
                files=[x for x in z.infolist() if not x.is_dir()]
                if len(files)!=1 or files[0].filename!=path.name[:-4] or files[0].file_size>MAX_CSV:
                    raise ValueError("archive format unrecognized")
                # Test archive CRC before publishing the file.
                if z.testzip() is not None: raise ValueError("archive CRC failure")
            try: os.link(temp,path)  # atomic, never overwrite delivered archive
            except FileExistsError: pass
    except urllib.error.HTTPError as exc:
        if exc.code in (401,403): _fetch_denied=True
        elif exc.code==429: _fetch_pause_until=time.monotonic()+3600
        LOG.warning("NSE archive fetch unavailable date=%s status=%s",day,exc.code)
    except (OSError,ValueError,zipfile.BadZipFile,urllib.error.URLError) as exc:
        LOG.warning("NSE archive fetch unavailable for %s: %s",day,type(exc).__name__)
    finally:
        if temp is not None: temp.unlink(missing_ok=True)
    return path

def _number(value):
    v = float(value)
    if not math.isfinite(v):
        raise ValueError("nonfinite")
    return v

def _row(path, day, contract):
    """Exact token AND economic identity. Reject duplicate or corrupt records."""
    if path.name != archive_name(day) or not path.is_file():
        return None, "report_missing"
    if path.stat().st_size > MAX_ZIP:
        return None, "report_oversize"
    try:
        with zipfile.ZipFile(path) as z:
            files = [f for f in z.infolist() if not f.is_dir()]
            if len(files) != 1 or files[0].filename != path.name[:-4] or files[0].file_size > MAX_CSV:
                return None, "report_format"
            with z.open(files[0]) as f:
                # Preserve identifiers and reject schema drift rather than guessing columns.
                d = pd.read_csv(f, usecols=FIELDS, dtype=str, keep_default_na=False,
                                encoding="utf-8-sig", on_bad_lines="error")
        # A mislabeled or mixed-day report must never yield a candle.
        ds = day.isoformat()
        if d.empty or not d.TradDt.eq(ds).all() or not d.BizDt.eq(ds).all() or not d.Sgmt.eq("FO").all() or not d.Src.eq("NSE").all():
            return None, "report_date_or_segment"
        exact = d.loc[d.FinInstrmId.eq(str(contract.token))]
        if len(exact) != 1:
            return None, "contract_missing_or_duplicate"
        r = exact.iloc[0]
        strike = _number(r.StrkPric)
        lot = _number(r.NewBrdLotQty)
        if (r.FinInstrmTp != "STO" or r.TckrSymb != contract.ticker.removesuffix(".NS")
                or r.XpryDt != contract.expiry.isoformat() or r.OptnTp != contract.kind
                or abs(strike - float(contract.strike)) > 1e-6 or lot != contract.lot):
            return None, "contract_identity_mismatch"
        vals = tuple(_number(r[k]) for k in ("OpnPric", "HghPric", "LwPric", "ClsPric", "TtlTradgVol"))
        o,h,l,c,v = vals
        if l <= 0 or v <= 0 or not v.is_integer() or h < max(o,c) or l > min(o,c):
            return None, "no_valid_traded_candle"
        return vals, "ok"
    except (OSError, ValueError, TypeError, KeyError, zipfile.BadZipFile, pd.errors.ParserError):
        return None, "report_invalid"

def history(directory, contract, target, as_of):
    """Read a continuous suffix of up to 32 actual trading sessions, >=9 needed.

    Only completed EOD files delivered by an authorized source. This is an
    after-close review, not proof that a historic file was known in real time.
    A missing session stops the history rather than silently filling/skipping it.
    """
    target, as_of = nse.as_ist(target), nse.as_ist(as_of)
    window = nse.session(target.date())
    if (window is None or target != window[1] or as_of < target + nse.PUBLICATION_DELAY
            or target.date() >= contract.expiry or contract.kind not in ("CE","PE")
            or not str(contract.token).isdigit()):
        return None, "not_completed_or_reference_invalid"
    rows, dates = [], []
    stop = "history_limit"
    for offset in range(MAX_DAYS):
        day = target.date() - timedelta(days=offset)
        if day < nse.FIRST or day in nse.PENDING:
            stop = "calendar_unknown"; break
        if nse.session(day) is None:
            continue
        vals, reason = _row(acquire_archive(directory,day), day, contract)
        if vals is None:
            stop = reason; break
        dates.append(pd.Timestamp(day, tz=nse.IST)); rows.append(vals)
        if len(rows) >= MAX_BARS:
            break
    if len(rows) < MIN_BARS:
        return None, f"{stop}:bars={len(rows)}"
    frame = pd.DataFrame(rows[::-1], index=pd.DatetimeIndex(dates[::-1]), columns=COLS)
    frame.attrs.update(source="nse_fo_final_udiff", volume_unit="native_traded_volume", contract_token=str(contract.token))
    return frame, f"ok:bars={len(rows)}"

def completed_periods(daily, tf, as_of, contract):
    """Research only: same contract, every NSE session, complete week/month."""
    if tf not in ("1w", "1mo") or daily is None or daily.empty:
        return pd.DataFrame(columns=COLS)
    if daily.attrs.get("source") != "nse_fo_final_udiff" or daily.attrs.get("contract_token") != str(contract.token):
        return pd.DataFrame(columns=COLS)
    d = daily.copy().sort_index()
    if d.index.has_duplicates or d.index.normalize().has_duplicates:
        return pd.DataFrame(columns=COLS)
    as_of = nse.as_ist(as_of)
    groups = {}
    for day in d.index.date:
        start = day - timedelta(days=day.weekday()) if tf == "1w" else day.replace(day=1)
        groups.setdefault(start, []).append(day)
    rows, ends = [], []
    for start, actual in sorted(groups.items()):
        end = nse.period_close(start, tf)
        if pd.isna(end) or end + nse.PUBLICATION_DELAY > as_of or end.date() >= contract.expiry:
            continue
        required = []
        day = start
        while day <= end.date():
            if day in nse.PENDING or day < nse.FIRST:
                required = []; break
            if nse.session(day):
                required.append(day)
            day += timedelta(days=1)
        if actual != required or not required:
            continue
        g = d.loc[[pd.Timestamp(day, tz=nse.IST) for day in required]]
        rows.append([g.Open.iloc[0], g.High.max(), g.Low.min(), g.Close.iloc[-1], g.Volume.sum()])
        ends.append(end)
    out = pd.DataFrame(rows, index=pd.DatetimeIndex(ends), columns=COLS)
    out.attrs.update(daily.attrs)
    return out

def overlap_count(broker,exchange):
    if broker is None or broker.empty or not isinstance(broker.index,pd.DatetimeIndex):
        return 0
    b=broker.index.tz_localize(nse.IST) if broker.index.tz is None else broker.index.tz_convert(nse.IST)
    return len(b.normalize().intersection(exchange.index))

def compatible(broker, exchange):
    """Do not mix sources. Compare overlapping OHLC; native volume units may differ."""
    if broker is None or broker.empty:
        return True
    if not isinstance(broker.index, pd.DatetimeIndex) or not set(COLS) <= set(broker.columns):
        return False
    b = broker.copy()
    if b.index.tz is None: b.index = b.index.tz_localize(nse.IST)
    else: b.index = b.index.tz_convert(nse.IST)
    b.index = b.index.normalize()
    if b.index.has_duplicates:
        return False
    overlap = b.index.intersection(exchange.index)
    if not len(overlap):
        return True
    diff = (b.loc[overlap, COLS[:4]].astype(float) - exchange.loc[overlap, COLS[:4]]).abs()
    return bool(diff.le(.01 + 1e-9).all().all())

class ArchiveQueue:
    """At most one disk reader and eight outstanding jobs; no network access."""
    def __init__(self, reader=history, ttl=300):
        self.reader = reader; self.ttl = ttl
        self.lock = threading.Lock()
        self.jobs = {}
        self.pool = None

    def request(self, directory, contract, target, as_of, on_complete=None):
        key = (str(directory), contract, str(target))
        with self.lock:
            now = time.monotonic()
            for k,(f,started,delivered) in list(self.jobs.items()):
                if f.done() and delivered and now-started >= self.ttl:
                    self.jobs.pop(k)
            if key not in self.jobs:
                if len(self.jobs) >= 8:
                    finished = [(k, started) for k,(f,started,_) in self.jobs.items() if f.done()]
                    if not finished: return None, "reader_busy"
                    self.jobs.pop(min(finished, key=lambda x:x[1])[0])
                if self.pool is None: self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="imt-fo-archive")
                f = self.pool.submit(self.reader, directory, contract, target, as_of)
                self.jobs[key] = (f, now, False)
                if on_complete is not None: f.add_done_callback(on_complete)
                return None, "archive_pending"
            f,started,_ = self.jobs[key]
            if not f.done(): return None, "archive_pending"
            try:
                frame, reason = f.result()
                self.jobs[key] = (f, started, True)
                return (frame.copy() if frame is not None else None), reason
            except Exception:
                LOG.exception("NSE archive reader failed")
                return None, "reader_error"

ARCHIVE = ArchiveQueue()

def resolve(contract, target, now, broker, broker_complete):
    """Fallback only when broker history unavailable/inadequate.
    In shadow mode record results but never return exchange data to ranks.
    A complete (even weak) broker candle always wins; no cherry-picking.
    """
    if not configured():
        return broker, "off", False
    def report(future):
        try:
            sample, why = future.result()
            overlap=overlap_count(broker,sample) if sample is not None else 0
            parity = compatible(broker, sample) if overlap else None
            LOG.warning("NSE DAILY archive result %s %s: %s broker_complete=%s overlap=%s ohlc_compatible=%s",
                        contract.ticker, target, why, broker_complete, overlap, parity)
        except Exception:
            LOG.exception("NSE DAILY archive result unavailable")
    frame, reason = ARCHIVE.request(os.environ["IMT_NSE_FO_BHAVCOPY_DIR"],contract,target,now,report)
    if frame is not None and not compatible(broker,frame):
        frame = None; reason = "broker_archive_ohlc_conflict"
    LOG.info("NSE DAILY archive %s %s %s broker_complete=%s mode=%s",
             contract.ticker, target, reason, broker_complete, mode())
    if mode() != "rank" or broker_complete:
        return broker, reason, False
    if frame is not None:
        return frame, reason, True
    return broker, reason, False
