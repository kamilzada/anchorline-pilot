"""Public news and filings: RSS/Atom feeds. The LLM judges them; sources earn trust over time."""
from __future__ import annotations

import calendar
import datetime as dt
import html
import re
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, List, Optional

import feedparser
import requests

from . import config, db

STATIC_FEEDS = [
    ("CNBC", "https://www.cnbc.com/id/100003114/device/rss/rss.html"),
    ("CNBC Earnings", "https://www.cnbc.com/id/15839135/device/rss/rss.html"),
    ("MarketWatch", "https://feeds.content.dowjones.io/public/rss/mw_topstories"),
    ("Federal Reserve", "https://www.federalreserve.gov/feeds/press_all.xml"),
    ("SEC EDGAR 8-K", "https://www.sec.gov/cgi-bin/browse-edgar?action=getcurrent&type=8-K&count=40&output=atom"),
    ("Google News", "https://news.google.com/rss/search?q=stocks+earnings+OR+upgrade+OR+downgrade+OR+FDA+OR+acquisition+when:1d&hl=en-US&gl=US&ceid=US:en"),
]


def _feeds() -> List[Dict[str, Any]]:
    feeds = [{"name": n, "url": u, "ticker": None} for n, u in STATIC_FEEDS]
    for t in config.WATCHLIST:
        feeds.append({"name": "Yahoo Finance", "ticker": t,
                      "url": "https://feeds.finance.yahoo.com/rss/2.0/headline?s=%s&region=US&lang=en-US" % t})
    return feeds


def _clean(s: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s or ""))).strip()


def _fetch(feed: Dict[str, Any]) -> List[Dict[str, Any]]:
    headers = {"User-Agent": config.SEC_USER_AGENT if "sec.gov" in feed["url"] else "Mozilla/5.0 AnchorlinePilot"}
    try:
        r = requests.get(feed["url"], headers=headers, timeout=15)
        r.raise_for_status()
    except requests.RequestException:
        return []
    parsed = feedparser.parse(r.content)
    out = []
    for e in parsed.entries[:30]:
        url = e.get("link")
        title = _clean(e.get("title", ""))
        if not url or not title:
            continue
        pub = None
        if e.get("published_parsed"):
            pub = dt.datetime.fromtimestamp(calendar.timegm(e.published_parsed), dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        elif e.get("updated_parsed"):
            pub = dt.datetime.fromtimestamp(calendar.timegm(e.updated_parsed), dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        src = feed["name"]
        s = e.get("source")
        if s and getattr(s, "get", None) and s.get("title"):
            src = "%s (via Google News)" % _clean(s.get("title"))
        out.append({"url": url, "title": title, "source": src, "published": pub or db.utcnow(),
                    "summary": _clean(e.get("summary", ""))[:400],
                    "tickers": feed["ticker"] or ""})
    return out


def ingest() -> int:
    """Fetch every feed; store new items. Returns number of new items."""
    feeds = _feeds()
    with ThreadPoolExecutor(max_workers=12) as ex:
        results = list(ex.map(_fetch, feeds))
    new = 0
    now = db.utcnow()
    for items in results:
        for it in items:
            if db.one("SELECT id FROM news WHERE url=?", (it["url"],)):
                continue
            db.x("INSERT INTO news(url,title,source,published,fetched_at,summary,tickers) VALUES(?,?,?,?,?,?,?)",
                 (it["url"], it["title"], it["source"], it["published"], now, it["summary"], it["tickers"]))
            new += 1
    return new


def source_stats() -> Dict[str, Dict[str, Any]]:
    from .rules import reliability
    out = {}
    for r in db.q("SELECT * FROM sources"):
        out[r["name"]] = {"wins": r["wins"], "losses": r["losses"],
                          "reliability": reliability(r["wins"], r["losses"]),
                          "avg_pnl_pct": (r["pnl_pct_sum"] / (r["wins"] + r["losses"])) if (r["wins"] + r["losses"]) else 0.0}
    return out


def record_outcome(source: Optional[str], pnl_pct: float) -> None:
    """Learning step: after a trade closes, credit or debit the source that triggered it."""
    if not source:
        return
    db.x("INSERT OR IGNORE INTO sources(name) VALUES(?)", (source,))
    if pnl_pct > 0:
        db.x("UPDATE sources SET wins=wins+1, pnl_pct_sum=pnl_pct_sum+? WHERE name=?", (pnl_pct, source))
    else:
        db.x("UPDATE sources SET losses=losses+1, pnl_pct_sum=pnl_pct_sum+? WHERE name=?", (pnl_pct, source))


def fresh_for_llm(hours: int = 20, limit: int = 70) -> List[Dict[str, Any]]:
    """Unseen recent headlines, ranked by source reliability x recency (low-trust sources sink)."""
    cutoff = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ")
    rows = db.q("SELECT * FROM news WHERE published>=? AND seen=0 ORDER BY published DESC LIMIT 600", (cutoff,))
    stats = source_stats()
    now = dt.datetime.now(dt.timezone.utc)
    ranked = []
    for r in rows:
        rel = stats.get(r["source"], {}).get("reliability", 0.5)
        try:
            age_h = (now - dt.datetime.strptime(r["published"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc)).total_seconds() / 3600
        except ValueError:
            age_h = hours
        score = rel * (0.5 ** (age_h / 8.0))
        r["reliability"] = rel
        r["n_trades"] = stats.get(r["source"], {}).get("wins", 0) + stats.get(r["source"], {}).get("losses", 0)
        r["age_h"] = age_h
        ranked.append((score, r))
    ranked.sort(key=lambda t: t[0], reverse=True)
    return [r for _, r in ranked[:limit]]


def mark_seen(ids: List[int]) -> None:
    for i in ids:
        db.x("UPDATE news SET seen=1 WHERE id=?", (i,))
