"""
angel_feed.py - real-time, verified NSE data layer for Angel One SmartAPI.

Install:  pip install smartapi-python pyotp requests logzero websocket-client
Env vars: ANGEL_API_KEY, ANGEL_CLIENT, ANGEL_PIN, ANGEL_TOTP  (TOTP secret)

Streamlit usage:
    import angel_feed, streamlit as st

    @st.cache_resource            # starts ONE background worker for all users
    def get_feed():
        return angel_feed.start(SYMBOLS)   # e.g. ["RELIANCE", "TCS", "Nifty 50"]

    feed = get_feed()

    @st.fragment(run_every=5)     # UI only READS saved data, never fetches
    def panel():
        s = feed.status()
        st.caption(f"{s['state']} | data as of {s['as_of']} | "
                   f"{s['covered']}/{s['total']} symbols")
        bars = feed.get_bars("RELIANCE", 100)   # chart reads from this instantly

How it works:
  * Quotes: getMarketData FULL, 50 symbols per call -> 169 stocks = 4 calls.
  * History: getCandleData ONLY for missing days, throttled under the limits.
  * Stored in SQLite, so the UI loads instantly and survives restarts.
  * A daily bar is marked final only after 15:35 IST and only when the
    exchange feed time is >= 15:29. Old prices are never substituted.
"""
import os, time, json, sqlite3, threading, logging, datetime as dt
from zoneinfo import ZoneInfo
import requests, pyotp
from SmartApi import SmartConnect

IST = ZoneInfo("Asia/Kolkata")
DB = os.environ.get("FEED_DB", "feed.db")
MASTER_URL = ("https://margincalculator.angelbroking.com/OpenAPI_File/files/"
              "OpenAPIScripMaster.json")
OPEN_T, CLOSE_T, FINAL_T = dt.time(9, 15), dt.time(15, 30), dt.time(15, 35)
NSE_HOLIDAYS = set()   # add "YYYY-MM-DD" strings for NSE holidays
log = logging.getLogger("feed")


# ---------- time / calendar ----------
def now_ist():
    return dt.datetime.now(IST)


def is_trading_day(d):
    return d.weekday() < 5 and d.isoformat() not in NSE_HOLIDAYS


def market_open(now=None):
    now = now or now_ist()
    return is_trading_day(now.date()) and OPEN_T <= now.time() < CLOSE_T


def expected_daily_date(now=None):
    """Date of the daily candle that must exist right now."""
    now = now or now_ist()
    d = now.date()
    if is_trading_day(d) and now.time() >= FINAL_T:
        return d
    d -= dt.timedelta(days=1)
    while not is_trading_day(d):
        d -= dt.timedelta(days=1)
    return d


def _parse_ft(s):
    for f in ("%d-%b-%Y %H:%M:%S", "%Y-%m-%d %H:%M:%S", "%d-%m-%Y %H:%M:%S"):
        try:
            return dt.datetime.strptime(s, f).replace(tzinfo=IST)
        except Exception:
            pass
    return None


# ---------- storage ----------
def q(sql, args=()):
    c = sqlite3.connect(DB, timeout=30)
    c.row_factory = sqlite3.Row
    try:
        rows = c.execute(sql, args).fetchall()
        c.commit()
        return rows
    finally:
        c.close()


def init_db():
    q("""CREATE TABLE IF NOT EXISTS bars(
        symbol TEXT, day TEXT, o REAL, h REAL, l REAL, c REAL, v REAL,
        final INTEGER, PRIMARY KEY(symbol, day))""")
    q("""CREATE TABLE IF NOT EXISTS live(
        symbol TEXT PRIMARY KEY, ltp REAL, o REAL, h REAL, l REAL,
        prev_close REAL, v REAL, feed_time TEXT, fetched_at TEXT)""")


def upsert_bar(sym, day, o, h, l, c, v, final):
    q("INSERT OR REPLACE INTO bars VALUES(?,?,?,?,?,?,?,?)",
      (sym, day, o, h, l, c, v, int(final)))


# ---------- instruments ----------
def load_master():
    p = "scripmaster.json"
    if not os.path.exists(p) or time.time() - os.path.getmtime(p) > 86400:
        r = requests.get(MASTER_URL, timeout=60)
        r.raise_for_status()
        with open(p, "wb") as f:
            f.write(r.content)
    with open(p) as f:
        return json.load(f)


def resolve(names):
    idx = {m["symbol"].upper(): m["token"]
           for m in load_master() if m.get("exch_seg") == "NSE"}
    out = {}
    for n in names:
        t = idx.get(n.upper() + "-EQ") or idx.get(n.upper())
        if t:
            out[n] = t
        else:
            log.warning("No token found for %s", n)
    return out


class _Throttle:
    def __init__(self, per_sec):
        self.gap, self.t, self.l = 1.0 / per_sec, 0.0, threading.Lock()

    def wait(self):
        with self.l:
            d = self.t + self.gap - time.monotonic()
            if d > 0:
                time.sleep(d)
            self.t = time.monotonic()


# ---------- feed ----------
class Feed:
    def __init__(self, names):
        init_db()
        self.tok = resolve(names)
        self.by_tok = {v: k for k, v in self.tok.items()}
        self.api, self.login_day = None, None
        self.hist_t = _Throttle(1.5)   # ~90/min, under the 120/min cap
        self.quote_t = _Throttle(0.9)  # under 1 request/second
        self._bf = 0.0

    def login(self):
        self.api = SmartConnect(api_key=os.environ["ANGEL_API_KEY"])
        r = self.api.generateSession(
            os.environ["ANGEL_CLIENT"], os.environ["ANGEL_PIN"],
            pyotp.TOTP(os.environ["ANGEL_TOTP"]).now())
        if not r.get("status"):
            raise RuntimeError(r.get("message", "login failed"))
        self.login_day = now_ist().date()

    def _call(self, fn, *a):
        for attempt in range(3):
            msg = ""
            try:
                if self.api is None or self.login_day != now_ist().date():
                    self.login()
                r = getattr(self.api, fn)(*a)
                if isinstance(r, dict) and r.get("status"):
                    return r["data"]
                msg = str(r)
            except Exception as e:
                msg = str(e)
            log.warning("%s failed: %s", fn, msg[:150])
            if "token" in msg.lower() or "session" in msg.lower():
                self.api = None
            time.sleep(2 * (attempt + 1))   # backoff, also eases 403 limits
        return None

    # --- history: only fetch what is missing ---
    def backfill(self, days=150):
        exp, now = expected_daily_date(), now_ist()
        for name, tok in self.tok.items():
            r = q("SELECT MAX(day) d FROM bars WHERE symbol=? AND final=1", (name,))
            last = r[0]["d"]
            if last and last >= exp.isoformat():
                continue
            start = (dt.date.fromisoformat(last) + dt.timedelta(days=1)
                     if last else exp - dt.timedelta(days=days))
            self.hist_t.wait()
            rows = self._call("getCandleData", {
                "exchange": "NSE", "symboltoken": tok, "interval": "ONE_DAY",
                "fromdate": start.strftime("%Y-%m-%d 09:15"),
                "todate": now.strftime("%Y-%m-%d %H:%M")})
            for ts, o, h, l, c, v in rows or []:
                day = ts[:10]
                fin = day < now.date().isoformat() or now.time() >= FINAL_T
                upsert_bar(name, day, o, h, l, c, v, fin)
        self._bf = time.time()

    # --- live quotes: 50 symbols per call ---
    def poll_live(self):
        toks, now = list(self.tok.values()), now_ist()
        today = now.date().isoformat()
        for i in range(0, len(toks), 50):
            self.quote_t.wait()
            d = self._call("getMarketData", "FULL", {"NSE": toks[i:i + 50]})
            for r in (d or {}).get("fetched", []):
                name = self.by_tok.get(str(r.get("symbolToken")))
                if not name:
                    continue
                ft = _parse_ft(r.get("exchFeedTime"))
                q("INSERT OR REPLACE INTO live VALUES(?,?,?,?,?,?,?,?,?)",
                  (name, r.get("ltp"), r.get("open"), r.get("high"),
                   r.get("low"), r.get("close"), r.get("tradeVolume"),
                   ft.isoformat() if ft else None, now.isoformat()))
                # after close, build today's bar from the final quote
                if is_trading_day(now.date()) and now.time() >= CLOSE_T:
                    final = bool(ft and ft.date().isoformat() == today
                                 and ft.time() >= dt.time(15, 29)
                                 and now.time() >= FINAL_T)
                    upsert_bar(name, today, r.get("open"), r.get("high"),
                               r.get("low"), r.get("ltp"),
                               r.get("tradeVolume"), final)

    # --- reads for the UI ---
    def get_bars(self, name, n=100):
        rows = q("SELECT day,o,h,l,c,v,final FROM bars WHERE symbol=? "
                 "ORDER BY day DESC LIMIT ?", (name, n))
        bars = [dict(r) for r in reversed(rows)]
        if market_open():
            lv = q("SELECT * FROM live WHERE symbol=?", (name,))
            if lv:
                x, today = lv[0], now_ist().date().isoformat()
                bars = [b for b in bars if b["day"] != today]
                bars.append({"day": today, "o": x["o"], "h": x["h"],
                             "l": x["l"], "c": x["ltp"], "v": x["v"],
                             "final": 0})
        return bars

    def status(self):
        now, total = now_ist(), len(self.tok)
        exp = expected_daily_date(now)
        live = q("SELECT feed_time FROM live")
        fts = [_parse_ft_iso(r["feed_time"]) for r in live if r["feed_time"]]
        newest = max(fts) if fts else None
        if market_open(now):
            ok = newest and (now - newest).total_seconds() < 120 \
                and len(fts) >= 0.95 * total
            state, covered = ("LIVE" if ok else "DELAYED"), len(fts)
        else:
            covered = q("SELECT COUNT(*) n FROM bars WHERE day=? AND final=1",
                        (exp.isoformat(),))[0]["n"]
            state = "FINAL" if covered >= total else "WAITING"
        return {"state": state, "expected": exp.isoformat(),
                "covered": covered, "total": total,
                "as_of": newest.strftime("%d %b %H:%M:%S IST") if newest else "n/a"}

    # --- background worker ---
    def run_forever(self):
        try:
            self.poll_live()
        except Exception:
            log.exception("initial poll")
        while True:
            try:
                now = now_ist()
                if time.time() - self._bf > 300:
                    self.backfill()
                active = is_trading_day(now.date()) and \
                    OPEN_T <= now.time() < dt.time(16, 30)
                if active:
                    self.poll_live()
                    time.sleep(5)
                else:
                    time.sleep(60)
            except Exception:
                log.exception("worker loop")
                time.sleep(10)


def _parse_ft_iso(s):
    return dt.datetime.fromisoformat(s)


def start(names):
    f = Feed(names)
    threading.Thread(target=f.run_forever, daemon=True).start()
    return f
