"""Unique visitor counter for Incredible Market Terminal.

One person = one visitor, no matter how many searches/clicks/reruns they make.

Identity (best available first):
  1. Logged-in Firebase user      -> "u_<uid>"
  2. Browser cookie (1 year)      -> "a_<random>"
  3. Session only (fallback)      -> "a_<random>" (new per browser tab session)

If someone browses anonymously and then logs in, the anonymous record is
linked to their account so they are not counted twice.

Storage:
  * Firestore, if st.secrets has "firebase_service_account"  (recommended: survives restarts)
  * Otherwise a local SQLite file (visitors.db) - resets if your host wipes local disk.
"""
import base64
import json
import os
import re
import sqlite3
import threading
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import streamlit as st

IST = ZoneInfo("Asia/Kolkata")
COOKIE_NAME = "imt_vid"
COOKIE_MAX_AGE = 365 * 24 * 3600
_ANON_RE = re.compile(r"^a_[0-9a-f]{32}$")
_DB_PATH = Path(os.environ.get("IMT_VISITOR_DB", Path(__file__).resolve().with_name("visitors.db")))
_lock = threading.Lock()


def _now():
    return datetime.now(IST).isoformat(timespec="seconds")


def _today():
    return datetime.now(IST).strftime("%Y-%m-%d")


# ---------------------------------------------------------------- identity
def _user_id(auth):
    """Firebase user id from the login state (dict or object). None if not logged in."""
    if not auth:
        return None
    get = auth.get if isinstance(auth, dict) else (lambda k, d=None: getattr(auth, k, d))
    uid = get("localId") or get("uid") or get("user_id")
    if uid:
        return re.sub(r"[^A-Za-z0-9_-]", "", str(uid))[:128] or None
    token = get("idToken") or get("id_token")
    if not token:
        return None
    try:
        payload = token.split(".")[1]
        payload += "=" * (-len(payload) % 4)
        claims = json.loads(base64.urlsafe_b64decode(payload))
        uid = claims.get("user_id") or claims.get("sub")
        return re.sub(r"[^A-Za-z0-9_-]", "", str(uid))[:128] or None
    except Exception:
        return None


def _set_cookie(value):
    try:
        from streamlit_cookies_controller import CookieController
        CookieController(key="imt_vc_cookie").set(COOKIE_NAME, value, max_age=COOKIE_MAX_AGE, path="/")
    except Exception:
        pass  # package missing -> falls back to per-session id


def _anon_id():
    cached = st.session_state.get("imt_vc_anon")
    if cached:
        return cached
    cookie = None
    try:
        cookie = st.context.cookies.get(COOKIE_NAME)
    except Exception:
        pass
    if cookie and _ANON_RE.match(cookie):
        st.session_state["imt_vc_anon"] = cookie
        return cookie
    new_id = "a_" + uuid.uuid4().hex
    st.session_state["imt_vc_anon"] = new_id
    _set_cookie(new_id)
    return new_id


# ---------------------------------------------------------------- storage
@st.cache_resource
def _firestore_client():
    try:
        sa = st.secrets.get("firebase_service_account")
    except Exception:
        return None
    if not sa:
        return None
    try:
        import firebase_admin
        from firebase_admin import credentials, firestore
        if not firebase_admin._apps:
            firebase_admin.initialize_app(credentials.Certificate(dict(sa)))
        return firestore.client()
    except Exception:
        return None


def _sqlite():
    con = sqlite3.connect(_DB_PATH, timeout=10)
    con.execute("CREATE TABLE IF NOT EXISTS visitors (id TEXT PRIMARY KEY, kind TEXT, "
                "first_seen TEXT, last_seen TEXT, visits INTEGER, linked_to TEXT DEFAULT '')")
    con.execute("CREATE TABLE IF NOT EXISTS visitor_days (day TEXT, id TEXT, PRIMARY KEY (day, id))")
    return con


def _write(vid, kind, anon_id=None):
    now, day = _now(), _today()
    db = _firestore_client()
    if db is not None:
        from google.cloud import firestore as gcf
        ref = db.collection("visitors").document(vid)
        if ref.get().exists:
            ref.update({"last_seen": now, "visits": gcf.Increment(1)})
        else:
            ref.set({"kind": kind, "first_seen": now, "last_seen": now, "visits": 1, "linked_to": ""})
        db.collection("visitor_days").document(f"{day}_{vid}").set({"day": day, "id": vid})
        if anon_id:  # anonymous -> logged in: merge, don't double count
            aref = db.collection("visitors").document(anon_id)
            if aref.get().exists:
                aref.update({"linked_to": vid})
            db.collection("visitor_days").document(f"{day}_{anon_id}").delete()
        return
    with _lock, _sqlite() as con:
        if con.execute("SELECT 1 FROM visitors WHERE id=?", (vid,)).fetchone():
            con.execute("UPDATE visitors SET last_seen=?, visits=visits+1 WHERE id=?", (now, vid))
        else:
            con.execute("INSERT INTO visitors (id,kind,first_seen,last_seen,visits,linked_to) "
                        "VALUES (?,?,?,?,1,'')", (vid, kind, now, now))
        con.execute("INSERT OR IGNORE INTO visitor_days (day,id) VALUES (?,?)", (day, vid))
        if anon_id:
            con.execute("UPDATE visitors SET linked_to=? WHERE id=?", (vid, anon_id))
            con.execute("DELETE FROM visitor_days WHERE day=? AND id=?", (day, anon_id))


# ---------------------------------------------------------------- public API
def track_visitor(auth_data=None):
    """Call once per script run. Counts each person once per session; never raises."""
    try:
        done = st.session_state.setdefault("imt_vc_done", set())
        anon = _anon_id()
        uid = _user_id(auth_data or st.session_state.get("imt_firebase_auth"))
        vid, kind = ("u_" + uid, "user") if uid else (anon, "anon")
        if vid in done:
            return
        done.add(vid)
        _write(vid, kind, anon if kind == "user" else None)
    except Exception:
        pass  # a counter must never break the app


def get_visitor_stats():
    """Returns dict: total, logged_in, anonymous, today, last_7_days (all unique people)."""
    day = _today()
    d7 = (datetime.now(IST) - timedelta(days=6)).strftime("%Y-%m-%d")
    db = _firestore_client()
    if db is not None:
        def _count(q):
            return q.count().get()[0][0].value
        col = db.collection("visitors")
        total = _count(col) - _count(col.where("linked_to", ">", ""))
        logged_in = _count(col.where("kind", "==", "user"))
        days = db.collection("visitor_days")
        today = _count(days.where("day", "==", day))
        week = len({d.to_dict().get("id") for d in days.where("day", ">=", d7).stream()})
        return {"total": total, "logged_in": logged_in, "anonymous": total - logged_in,
                "today": today, "last_7_days": week}
    with _lock, _sqlite() as con:
        total = con.execute("SELECT COUNT(*) FROM visitors WHERE linked_to=''").fetchone()[0]
        logged_in = con.execute("SELECT COUNT(*) FROM visitors WHERE kind='user'").fetchone()[0]
        today = con.execute("SELECT COUNT(DISTINCT id) FROM visitor_days WHERE day=?", (day,)).fetchone()[0]
        week = con.execute("SELECT COUNT(DISTINCT id) FROM visitor_days WHERE day>=?", (d7,)).fetchone()[0]
    return {"total": total, "logged_in": logged_in, "anonymous": total - logged_in,
            "today": today, "last_7_days": week}


@st.cache_data(ttl=60)
def _cached_stats():
    return get_visitor_stats()


def render_visitor_stats():
    """Admin-only widget: unique visitor numbers. Shows nothing for non-admins."""
    if st.session_state.get("imt_is_admin") is not True:
        return
    try:
        s = _cached_stats()
    except Exception:
        st.caption("Visitor stats unavailable right now.")
        return
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Today", s["today"])
    c2.metric("Last 7 days", s["last_7_days"])
    c3.metric("All time", s["total"])
    c4.metric("Logged-in", s["logged_in"])
    st.caption("Unique people, not page views. Refreshes every minute.")
