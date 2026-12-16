"""Free hosts wipe local disk on restart. Keep a compressed copy of the SQLite file in Supabase
(free tier) every few minutes and restore it at boot. No-op when SUPABASE_* are not set."""
from __future__ import annotations

import base64
import gzip
import os
import sqlite3
import tempfile

import requests

from . import config, db


def _enabled() -> bool:
    return bool(config.SUPABASE_URL and config.SUPABASE_SERVICE_KEY)


def _headers(extra=None):
    h = {"apikey": config.SUPABASE_SERVICE_KEY, "Authorization": "Bearer " + config.SUPABASE_SERVICE_KEY,
         "Content-Type": "application/json"}
    h.update(extra or {})
    return h


def save() -> bool:
    if not _enabled():
        return False
    tmp = tempfile.mktemp(suffix=".db")
    dst = sqlite3.connect(tmp)
    with db._lock:
        db.connect().backup(dst)
    dst.close()
    with open(tmp, "rb") as f:
        blob = base64.b64encode(gzip.compress(f.read())).decode()
    os.remove(tmp)
    r = requests.post(config.SUPABASE_URL + "/rest/v1/db_backup?on_conflict=id", timeout=30,
                      headers=_headers({"Prefer": "resolution=merge-duplicates"}),
                      json={"id": 1, "ts": db.utcnow(), "data": blob})
    return r.status_code < 300


def restore() -> bool:
    """Call BEFORE db.connect(). Only restores when there is no local database yet."""
    if not _enabled() or os.path.exists(config.DB_PATH):
        return False
    try:
        r = requests.get(config.SUPABASE_URL + "/rest/v1/db_backup?id=eq.1&select=data", headers=_headers(), timeout=30)
        rows = r.json()
        if r.status_code == 200 and rows:
            d = os.path.dirname(config.DB_PATH)
            if d:
                os.makedirs(d, exist_ok=True)
            with open(config.DB_PATH, "wb") as f:
                f.write(gzip.decompress(base64.b64decode(rows[0]["data"])))
            return True
    except Exception:
        pass
    return False
