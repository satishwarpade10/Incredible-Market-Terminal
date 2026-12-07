"""Server-only result storage. No user credentials, orders or subscription data.
SQLite is durable only on a persistent mount. Optional Firestore mirror uses the
existing service account, when explicitly enabled. Readers never call Firestore.
"""
from __future__ import annotations
import io
import json
import logging
import os
import sqlite3
import time
from pathlib import Path
from threading import RLock
import pandas as pd

LOG = logging.getLogger('imt.autoscan')
SCHEMA = 'v4-1'


def pack(frame):
    return json.dumps({'frame': frame.to_json(orient='split', date_format='iso', double_precision=15),
                       'attrs': frame.attrs}, default=str, separators=(',', ':'))


def unpack(payload):
    data = json.loads(payload)
    frame = pd.read_json(io.StringIO(data['frame']), orient='split', convert_dates=False, dtype=False)
    frame.attrs.update(data['attrs'])
    return frame


class ResultStore:
    def __init__(self, path=None):
        mounted = os.path.ismount('/var/data')
        self.path = Path(path or os.environ.get('IMT_SCAN_DB_PATH') or
                         ('/var/data/imt_scanner_v4.sqlite3' if mounted else '.imt_cache/imt_scanner_v4.sqlite3'))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.lock = RLock()
        self.db = sqlite3.connect(str(self.path), timeout=3, check_same_thread=False)
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.execute('CREATE TABLE IF NOT EXISTS results (id TEXT PRIMARY KEY, boundary TEXT NOT NULL, saved REAL NOT NULL, payload TEXT NOT NULL)')
        self.db.commit()
        self.remote = None
        self.remote_enabled = os.environ.get('IMT_SCAN_FIRESTORE', '0') == '1'
        if self.remote_enabled:
            try:
                import firebase_admin
                from firebase_admin import credentials, firestore
                raw = os.environ.get('IMT_FIREBASE_SA', '').strip()
                if not raw:
                    try:
                        import streamlit as st
                        raw = json.dumps(dict(st.secrets['firebase_service_account']))
                    except Exception:
                        raw = ''
                name = 'imt-scan-storage-v4'
                try:
                    app = firebase_admin.get_app(name)
                except ValueError:
                    app = firebase_admin.initialize_app(credentials.Certificate(json.loads(raw)), name=name) if raw else firebase_admin.initialize_app(name=name)
                self.remote = firestore.client(app=app).collection('imt_scanner_results_v4')
            except Exception as exc:
                LOG.warning('Firestore storage unavailable: %s; using local SQLite', type(exc).__name__)
        LOG.warning('Scanner result store: %s (Firestore enabled=%s, /var/data mounted=%s)', self.path, self.remote is not None, mounted)

    def get(self, key):
        with self.lock:
            row = self.db.execute('SELECT boundary,saved,payload FROM results WHERE id=?', (key,)).fetchone()
        if row is None:
            return None
        try:
            return (row[0], row[1], unpack(row[2]))
        except Exception:
            LOG.warning('Unreadable saved scan %s; will recompute', key[:10])
            return None

    def meta(self, key):
        # Scheduler's idle polling does not deserialize the result DataFrame.
        with self.lock:
            row = self.db.execute('SELECT boundary,saved,payload FROM results WHERE id=?', (key,)).fetchone()
        if row is None:
            return None
        try:
            return row[0], row[1], json.loads(row[2])['attrs']
        except Exception:
            return None

    def _put(self, key, boundary, saved, payload):
        with self.lock, self.db:
            self.db.execute('INSERT INTO results VALUES(?,?,?,?) ON CONFLICT(id) DO UPDATE SET boundary=excluded.boundary,saved=excluded.saved,payload=excluded.payload WHERE excluded.boundary>results.boundary OR (excluded.boundary=results.boundary AND excluded.saved>=results.saved)', (key, boundary, saved, payload))

    def restore(self, key):
        # Called by worker only. Browser never blocks on remote persistence.
        if self.remote is None:
            return
        try:
            snap = self.remote.document(key).get(timeout=3)
            if snap.exists:
                data = snap.to_dict()
                if data.get('schema') == SCHEMA:
                    self._put(key, data['boundary'], float(data['saved']), data['payload'])
        except Exception as exc:
            LOG.warning('Firestore restore unavailable: %s', type(exc).__name__)

    def put(self, key, boundary, frame):
        saved = time.time()
        payload = pack(frame)
        self._put(key, boundary, saved, payload)
        if self.remote is not None:
            try:
                if len(payload.encode('utf-8')) < 850000:
                    self.remote.document(key).set({'schema': SCHEMA, 'boundary': boundary, 'saved': saved, 'payload': payload}, timeout=3)
                else:
                    LOG.warning('Scan %s exceeds Firestore document budget; kept in SQLite', key[:10])
            except Exception as exc:
                LOG.warning('Firestore mirror unavailable: %s; local scan saved', type(exc).__name__)
        return saved

    def prune(self, keep, max_age=7*86400):
        with self.lock, self.db:
            rows = self.db.execute('SELECT id FROM results WHERE saved<?', (time.time()-max_age,)).fetchall()
            self.db.executemany('DELETE FROM results WHERE id=?', [(k,) for (k,) in rows if k not in keep])
