"""FastAPI app: three dashboards + the background scheduler."""
from __future__ import annotations

import datetime as dt
import html
import json
from contextlib import asynccontextmanager
from typing import Any, Dict, List

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse, JSONResponse

from . import backup, config, db, engine, news, rules as rules_mod, scheduler

_sched = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _sched
    backup.restore()
    db.connect()
    _sched = scheduler.build()
    _sched.start()
    yield
    _sched.shutdown(wait=False)


app = FastAPI(title="Anchorline pilot", lifespan=lifespan)
e = html.escape

CSS = """body{font:15px/1.5 system-ui,sans-serif;margin:0;background:#f6f7f9;color:#1b1f24}
header{background:#12263f;color:#fff;padding:14px 24px}header a{color:#9cc4ff;margin-right:16px;text-decoration:none}
main{max-width:1150px;margin:20px auto;padding:0 16px}h1{margin:0;font-size:20px}h2{margin:26px 0 8px;font-size:16px}
.cards{display:flex;gap:12px;flex-wrap:wrap}.card{background:#fff;border-radius:8px;padding:12px 16px;min-width:150px;box-shadow:0 1px 2px #0002}
.card b{display:block;font-size:22px}.pos{color:#0a7a3c}.neg{color:#b3261e}
table{border-collapse:collapse;width:100%;background:#fff;font-size:13px}th,td{padding:6px 8px;border-bottom:1px solid #e5e7eb;text-align:left;vertical-align:top}
th{background:#eef1f5}small{color:#667}a{color:#0b5cad}"""


def page(title: str, body: str) -> HTMLResponse:
    nav = '<a href="/">Home</a><a href="/karthik">Karthik (full)</a><a href="/anand">Mr Anand (summary)</a><a href="/family/1">Family view</a>'
    return HTMLResponse("<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'><title>%s</title><style>%s</style>"
                        "<header><h1>Anchorline Capital - News-Driven Pilot (paper trading)</h1>%s</header><main>%s"
                        "<p><small>Paper money only, real prices. Learning exercise, not investment advice. Updated %s UTC.</small></p></main>"
                        % (e(title), CSS, nav, body, db.utcnow()))


def money(v: Any) -> str:
    return "-" if v is None else "${:,.2f}".format(v)


def pct(v: Any) -> str:
    if v is None:
        return "-"
    return '<span class="%s">%+.2f%%</span>' % ("pos" if v >= 0 else "neg", v)


def spark(points: List[float], w: int = 720, h: int = 140) -> str:
    if len(points) < 2:
        return "<p><small>Equity curve will appear after a few updates.</small></p>"
    lo, hi = min(points), max(points)
    rng = (hi - lo) or 1
    pts = " ".join("%.1f,%.1f" % (i * w / (len(points) - 1), h - 8 - (p - lo) / rng * (h - 16)) for i, p in enumerate(points))
    return ("<svg viewBox='0 0 %d %d' width='100%%' style='max-width:%dpx;background:#fff;border-radius:8px'>"
            "<polyline fill='none' stroke='#0b5cad' stroke-width='2' points='%s'/></svg><small>low %s - high %s</small>" % (w, h, w, pts, money(lo), money(hi)))


def state() -> Dict[str, Any]:
    try:
        a = engine.broker().account()
        equity, cash = float(a["equity"]), float(a["cash"])
        live = True
    except Exception:
        s = db.one("SELECT * FROM snapshots ORDER BY id DESC LIMIT 1")
        equity, cash, live = (s["equity"], s["cash"], False) if s else (0.0, 0.0, False)
    snaps = db.q("SELECT equity FROM snapshots ORDER BY id")
    start = snaps[0]["equity"] if snaps else (equity or 100000.0)
    closed = db.q("SELECT * FROM trades WHERE status='closed' ORDER BY id")
    wins = sum(1 for t in closed if (t["pnl"] or 0) > 0)
    open_t = db.q("SELECT * FROM trades WHERE status IN ('open','pending_entry','pending_exit') ORDER BY id")
    return {"equity": equity, "cash": cash, "live": live, "start": 100000.0 if start == 0 else start,
            "curve": [s["equity"] for s in snaps][-400:], "closed": closed, "wins": wins, "open": open_t}


def cards(s: Dict[str, Any]) -> str:
    ret = (s["equity"] / s["start"] - 1) * 100 if s["start"] else 0
    items = [("Portfolio value", money(s["equity"])), ("Return", pct(ret)), ("Cash", money(s["cash"])),
             ("Completed trades", "%d <small>/ 20 target</small>" % len(s["closed"])),
             ("Win rate", "%.0f%%" % (100 * s["wins"] / len(s["closed"])) if s["closed"] else "-"),
             ("Open positions", str(len(s["open"])))]
    return "<div class=cards>%s</div>" % "".join("<div class=card><small>%s</small><b>%s</b></div>" % (k, v) for k, v in items)


@app.get("/healthz")
def healthz():
    return {"ok": True, "time": db.utcnow()}


@app.get("/", response_class=HTMLResponse)
def home():
    return page("Anchorline pilot", cards(state()) + """<h2>Dashboards</h2><ul>
<li><a href="/karthik">Karthik - every trade, reason, daily running cost</a></li>
<li><a href="/family/1">Client family (representative view; 14 families at /family/1 ... /family/14)</a></li>
<li><a href="/anand">Mr Anand - overall summary</a></li></ul>""")


@app.get("/anand", response_class=HTMLResponse)
def anand():
    s = state()
    last = db.q("SELECT * FROM trades WHERE status='closed' ORDER BY id DESC LIMIT 5")
    rows = "".join("<tr><td>%s</td><td>%s</td></tr>" % (e(t["symbol"]), pct(t["pnl_pct"])) for t in last) or "<tr><td colspan=2>No completed trades yet</td></tr>"
    best = max(s["closed"], key=lambda t: t["pnl_pct"] or -999, default=None)
    worst = min(s["closed"], key=lambda t: t["pnl_pct"] or 999, default=None)
    body = cards(s) + "<h2>Portfolio value over time</h2>" + spark(s["curve"])
    body += "<h2>Latest completed trades</h2><table><tr><th>Stock</th><th>Result</th></tr>%s</table>" % rows
    if best:
        body += "<p>Best trade: %s %s | Worst trade: %s %s</p>" % (e(best["symbol"]), pct(best["pnl_pct"]), e(worst["symbol"]), pct(worst["pnl_pct"]))
    return page("Summary", body)


@app.get("/family/{n}", response_class=HTMLResponse)
def family(n: int):
    fams = list(config.families().items())
    if n < 1 or n > len(fams):
        raise HTTPException(404, "unknown family")
    name, share = fams[n - 1]
    s = state()
    mine = s["equity"] * share
    ret = (s["equity"] / s["start"] - 1) * 100 if s["start"] else 0
    body = "<h2>%s - %.2f%% of the portfolio</h2>" % (e(name), share * 100)
    body += "<div class=cards><div class=card><small>Your share today</small><b>%s</b></div><div class=card><small>Started at</small><b>%s</b></div><div class=card><small>Return</small><b>%s</b></div></div>" % (
        money(mine), money(s["start"] * share), pct(ret))
    body += "<h2>Your share over time</h2>" + spark([p * share for p in s["curve"]])
    rows = ""
    for t in s["open"]:
        rows += "<tr><td>%s</td><td>%.1f</td><td>%s</td><td>%s</td></tr>" % (e(t["symbol"]), (t["qty"] or 0) * share, e(t["entry_date"] or "pending"), e(t["news_title"] or ""))
    body += "<h2>What we hold for you now</h2><table><tr><th>Stock</th><th>Your shares (pro-rata)</th><th>Bought</th><th>Because of</th></tr>%s</table>" % (rows or "<tr><td colspan=4>Nothing held right now</td></tr>")
    rows = "".join("<tr><td>%s</td><td>%s</td><td>%s</td></tr>" % (e(t["symbol"]), pct(t["pnl_pct"]), money((t["pnl"] or 0) * share)) for t in reversed(s["closed"]))
    body += "<h2>Completed trades (your share of profit)</h2><table><tr><th>Stock</th><th>Result</th><th>Your gain/loss</th></tr>%s</table>" % (rows or "<tr><td colspan=3>None yet</td></tr>")
    body += "<p><small>Choose family: %s</small></p>" % " ".join('<a href="/family/%d">%d</a>' % (i + 1, i + 1) for i in range(len(fams)))
    return page(name, body)


@app.get("/karthik", response_class=HTMLResponse)
def karthik():
    s = state()
    r = rules_mod.get()
    body = cards(s)
    if not s["live"]:
        body += "<p class=neg>Broker unreachable - showing last stored snapshot.</p>"
    body += "<h2>Portfolio value over time</h2>" + spark(s["curve"])
    trades = db.q("SELECT * FROM trades WHERE status!='cancelled' ORDER BY id DESC")
    rows = ""
    for t in trades:
        rows += ("<tr><td>%d</td><td><b>%s</b><br><small>%s</small></td><td>%s</td><td>%s<br><small>%s</small></td><td>%s<br><small>%s</small></td>"
                 "<td>%s</td><td>%s<br><small>%s</small></td></tr>") % (
            t["id"], e(t["symbol"]), e(t["status"]), t["qty"] or "", money(t["entry_price"]), e(t["entry_date"] or ""),
            money(t["exit_price"]), e(t["exit_reason"] or ""), pct(t["pnl_pct"]) if t["pnl_pct"] is not None else "-",
            e(t["reason"] or ""), '<a href="%s" target=_blank rel=noopener>%s</a> (%s, conf %.2f)' % (
                e(t["news_url"] or "#"), e((t["news_title"] or "")[:110]), e(t["news_source"] or ""), t["confidence"] or 0))
    body += "<h2>Every trade, with its reason and news source</h2><table><tr><th>#</th><th>Stock</th><th>Qty</th><th>Entry</th><th>Exit</th><th>P&amp;L</th><th>Reason / news</th></tr>%s</table>" % (rows or "<tr><td colspan=7>No trades yet</td></tr>")
    cost = db.q("SELECT day, SUM(in_tok) i, SUM(out_tok) o, SUM(cost) c, COUNT(*) n FROM llm_costs GROUP BY day ORDER BY day DESC")
    rows = "".join("<tr><td>%s</td><td>%d</td><td>%d</td><td>%d</td><td>%s</td><td>%s</td></tr>" % (
        e(c["day"]), c["n"], c["i"], c["o"], money(c["c"]), money(c["c"] + config.DAILY_INFRA_COST_USD)) for c in cost)
    body += "<h2>Daily cost of running the system</h2><table><tr><th>Day (UTC)</th><th>LLM calls</th><th>Input tok</th><th>Output tok</th><th>LLM cost</th><th>Total incl. hosting (%s/day configured)</th></tr>%s</table>" % (
        money(config.DAILY_INFRA_COST_USD), rows or "<tr><td colspan=6>No calls yet</td></tr>")
    st = news.source_stats()
    rows = "".join("<tr><td>%s</td><td>%.2f</td><td>%d/%d</td><td>%s</td></tr>" % (e(n), v["reliability"], v["wins"], v["losses"], pct(v["avg_pnl_pct"])) for n, v in sorted(st.items(), key=lambda kv: -kv[1]["reliability"]))
    body += "<h2>News source trust (learned)</h2><table><tr><th>Source</th><th>Reliability</th><th>Wins/Losses</th><th>Avg result</th></tr>%s</table>" % (rows or "<tr><td colspan=4>Learns after the first closed trade</td></tr>")
    body += "<h2>Current rules</h2><pre style='background:#fff;padding:10px'>%s</pre>" % e(json.dumps(r, indent=1))
    rl = db.q("SELECT * FROM rules_log ORDER BY id DESC LIMIT 20")
    rows = "".join("<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>" % (e(x["ts"]), e(x["origin"]), e(x["applied"] or ""), e(x["rejected"] or "")) for x in rl)
    body += "<h2>Changes to conditions</h2><table><tr><th>When</th><th>From</th><th>Applied</th><th>Rejected</th></tr>%s</table>" % (rows or "<tr><td colspan=4>None</td></tr>")
    em = db.q("SELECT * FROM emails ORDER BY id DESC LIMIT 20")
    rows = "".join("<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>" % (e(x["ts"]), e(x["sender"]), e(x["subject"]), e(x["action"])) for x in em)
    body += "<h2>Emails received</h2><table><tr><th>When</th><th>From</th><th>Subject</th><th>Handled as</th></tr>%s</table>" % (rows or "<tr><td colspan=4>None</td></tr>")
    runs = db.q("SELECT ts,kind,summary FROM runs ORDER BY id DESC LIMIT 40")
    rows = "".join("<tr><td>%s</td><td>%s</td><td>%s</td></tr>" % (e(x["ts"]), e(x["kind"]), e(x["summary"] or "")) for x in runs)
    body += "<h2>Decision log (including quiet days)</h2><table><tr><th>When</th><th>Type</th><th>What happened</th></tr>%s</table>" % rows
    return page("Karthik", body)


@app.get("/api/state")
def api_state():
    s = state()
    return JSONResponse({k: s[k] for k in ("equity", "cash", "live", "start")} | {"completed": len(s["closed"]), "open": len(s["open"])})
