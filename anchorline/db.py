"""SQLite storage: trades, news, sources, rules, emails, runs, costs, snapshots."""
from __future__ import annotations

import datetime as dt
import json
import os
import sqlite3
import threading
from typing import Any, Dict, List, Optional

from . import config

_lock = threading.RLock()
_conn: Optional[sqlite3.Connection] = None
_path: Optional[str] = None

SCHEMA = """
CREATE TABLE IF NOT EXISTS trades(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  symbol TEXT NOT NULL, qty REAL, status TEXT NOT NULL,
  created_at TEXT, entry_order_id TEXT, entry_time TEXT, entry_date TEXT, entry_price REAL,
  reason TEXT, confidence REAL, news_id INTEGER, news_title TEXT, news_url TEXT, news_source TEXT,
  exit_order_id TEXT, exit_time TEXT, exit_price REAL, exit_reason TEXT, pnl REAL, pnl_pct REAL
);
CREATE TABLE IF NOT EXISTS news(
  id INTEGER PRIMARY KEY AUTOINCREMENT, url TEXT UNIQUE, title TEXT, source TEXT,
  published TEXT, fetched_at TEXT, summary TEXT, tickers TEXT, seen INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS sources(name TEXT PRIMARY KEY, wins INTEGER DEFAULT 0, losses INTEGER DEFAULT 0, pnl_pct_sum REAL DEFAULT 0);
CREATE TABLE IF NOT EXISTS kv(k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS rules_log(id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, origin TEXT, applied TEXT, rejected TEXT, note TEXT);
CREATE TABLE IF NOT EXISTS emails(id INTEGER PRIMARY KEY AUTOINCREMENT, msgid TEXT UNIQUE, ts TEXT, sender TEXT, subject TEXT, body TEXT, action TEXT, result TEXT);
CREATE TABLE IF NOT EXISTS runs(id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, kind TEXT, summary TEXT, detail TEXT);
CREATE TABLE IF NOT EXISTS llm_costs(id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, day TEXT, purpose TEXT, in_tok INTEGER, out_tok INTEGER, cost REAL);
CREATE TABLE IF NOT EXISTS snapshots(id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, equity REAL, cash REAL);
CREATE TABLE IF NOT EXISTS reports(id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, subject TEXT, body TEXT, sent INTEGER);
"""


def utcnow() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def connect(path: Optional[str] = None) -> sqlite3.Connection:
    global _conn, _path
    with _lock:
        if _conn is not None and path is None:
            return _conn
        path = path or config.DB_PATH
        if _conn is None or _path != path:
            d = os.path.dirname(path)
            if d:
                os.makedirs(d, exist_ok=True)
            _conn = sqlite3.connect(path, check_same_thread=False)
            _conn.row_factory = sqlite3.Row
            _conn.executescript(SCHEMA)
            _path = path
        return _conn


def reset(path: str) -> None:
    """Point the module at another database (tests)."""
    global _conn, _path
    with _lock:
        if _conn is not None:
            _conn.close()
        _conn = None
        _path = None
        connect(path)


def q(sql: str, params: tuple = ()) -> List[Dict[str, Any]]:
    with _lock:
        cur = connect().execute(sql, params)
        return [dict(r) for r in cur.fetchall()]


def one(sql: str, params: tuple = ()) -> Optional[Dict[str, Any]]:
    rows = q(sql, params)
    return rows[0] if rows else None


def x(sql: str, params: tuple = ()) -> int:
    with _lock:
        c = connect()
        cur = c.execute(sql, params)
        c.commit()
        return cur.lastrowid


def kv_get(key: str, default: Any = None) -> Any:
    r = one("SELECT v FROM kv WHERE k=?", (key,))
    return json.loads(r["v"]) if r else default


def kv_set(key: str, value: Any) -> None:
    x("INSERT INTO kv(k,v) VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", (key, json.dumps(value)))


def log_run(kind: str, summary: str, detail: Any = None) -> None:
    x("INSERT INTO runs(ts,kind,summary,detail) VALUES(?,?,?,?)",
      (utcnow(), kind, summary, json.dumps(detail, default=str) if detail is not None else None))
