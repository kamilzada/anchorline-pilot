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

CSS = """
:root{--bg:#0e1824;--ink:#e9e5da;--mute:#8da0b4;--rule:#25374b;--brass:#c8a24a;--up:#36b37e;--down:#f0705e;--row:#122032}
*{box-sizing:border-box}html{-webkit-text-size-adjust:100%}
body{margin:0;background:var(--bg);color:var(--ink);font:14px/1.5 -apple-system,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;font-variant-numeric:tabular-nums}
a{color:#9cc3ea;text-decoration-color:#9cc3ea55;text-underline-offset:2px}a:hover{color:#fff}
a:focus-visible,summary:focus-visible{outline:2px solid var(--brass);outline-offset:2px}
.serif{font-family:"Iowan Old Style","Palatino Linotype",Palatino,Georgia,serif}
nav{display:flex;gap:6px;align-items:baseline;flex-wrap:wrap;padding:14px 28px;border-bottom:1px solid var(--rule)}
nav .brand{font-family:"Iowan Old Style",Palatino,Georgia,serif;font-size:19px;margin-right:auto;letter-spacing:.2px}
nav .brand small{display:block;font:12px -apple-system,Segoe UI,sans-serif;color:var(--mute);letter-spacing:0}
nav a{color:var(--mute);text-decoration:none;padding:6px 12px;border-bottom:2px solid transparent}
nav a.on,nav a:hover{color:var(--ink);border-color:var(--brass)}
main{max-width:1180px;margin:0 auto;padding:28px}
.hero{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,2fr);gap:36px;align-items:end;padding-bottom:26px;border-bottom:1px solid var(--rule)}
.hero .label{color:var(--mute);font-size:13px}
.hero .big{font:400 clamp(38px,6vw,60px)/1.05 "Iowan Old Style","Palatino Linotype",Palatino,Georgia,serif;margin:4px 0 6px;letter-spacing:-.5px}
.delta{font-size:16px}.up{color:var(--up)}.down{color:var(--down)}
.strip{display:flex;flex-wrap:wrap;border-bottom:1px solid var(--rule)}
.strip>div{flex:1 1 150px;padding:16px 20px 16px 0;margin-right:20px;border-right:1px solid var(--rule)}
.strip>div:last-child{border-right:0}
.strip .k{color:var(--mute);font-size:12.5px}.strip .v{font:400 24px "Iowan Old Style",Palatino,Georgia,serif}
h2{font:400 20px "Iowan Old Style","Palatino Linotype",Palatino,Georgia,serif;margin:34px 0 4px}
h2+p.sub{margin:0 0 12px;color:var(--mute);font-size:13px}
.wrap{overflow-x:auto}
table{border-collapse:collapse;width:100%;font-size:13px}
th{color:var(--mute);font-weight:500;text-align:left;padding:8px 10px;border-bottom:1px solid var(--brass);white-space:nowrap}
td{padding:9px 10px;border-bottom:1px solid var(--rule);vertical-align:top}
td.num,th.num{text-align:right;white-space:nowrap}
tr.why td{border-bottom:1px solid var(--rule);color:#c5ccd6;padding-top:0;background:var(--row)}
tr.main td{border-bottom:0;padding-bottom:3px}
.pill{display:inline-block;padding:1px 8px;border:1px solid var(--rule);border-radius:10px;font-size:12px;color:var(--mute)}
.pill.open{border-color:var(--brass);color:var(--brass)}
.chart{position:relative;margin:16px 0 4px}.chart svg{width:100%;height:auto;display:block;overflow:visible}
.tip{position:absolute;pointer-events:none;background:#09111a;border:1px solid var(--rule);padding:6px 10px;font-size:12.5px;white-space:nowrap;display:none;transform:translate(-50%,-110%)}
.dl{display:grid;grid-template-columns:max-content 1fr;gap:4px 24px;font-size:13px}.dl dt{color:var(--mute)}.dl dd{margin:0}
.tape{overflow:hidden;white-space:nowrap;border-bottom:1px solid var(--rule);background:#0a131d;font-size:12.5px}
.tape-in{display:inline-flex;gap:30px;padding:7px 0;animation:tape 90s linear infinite}
.tape:hover .tape-in{animation-play-state:paused}
@keyframes tape{from{transform:translateX(0)}to{transform:translateX(-50%)}}
@media(prefers-reduced-motion:reduce){.tape{overflow-x:auto}.tape-in{animation:none}}
.tk b{font-weight:600;letter-spacing:.3px;margin-right:6px}.tk i{font-style:normal;margin-left:6px}.tk span.p{color:var(--mute)}
.tkr{display:inline-block;font:600 12px ui-monospace,"SF Mono",Menlo,Consolas,monospace;letter-spacing:.6px;padding:1px 7px;border:1px solid var(--brass);color:var(--brass);border-radius:3px}
.chips{display:flex;flex-wrap:wrap;gap:10px;margin:8px 0}
.chip{border:1px solid var(--rule);padding:8px 12px;min-width:130px}
.chip .tkr{margin-bottom:4px}.chip .px{font:400 18px "Iowan Old Style",Palatino,Georgia,serif}.chip small{display:block;color:var(--mute)}
.note{color:var(--mute);font-size:12.5px;margin-top:36px;padding-top:14px;border-top:1px solid var(--rule)}
.warn{border-left:3px solid var(--down);padding:6px 12px;background:var(--row)}
@media(max-width:760px){.hero{grid-template-columns:1fr}main{padding:18px}nav{padding:12px 16px}.strip>div{border-right:0}}
"""

JS = """
document.querySelectorAll('.chart').forEach(function(c){
  var d=JSON.parse(c.dataset.pts), svg=c.querySelector('svg'), tip=c.querySelector('.tip'), cross=c.querySelector('.cross'), dot=c.querySelector('.dot');
  var W=+svg.dataset.w,H=+svg.dataset.h,lo=+svg.dataset.lo,hi=+svg.dataset.hi,pre=c.dataset.pre||'$';
  function xy(i){return [i*W/(d.length-1),H-10-(d[i][1]-lo)/((hi-lo)||1)*(H-24)]}
  svg.addEventListener('mousemove',function(ev){
    var r=svg.getBoundingClientRect(),i=Math.round((ev.clientX-r.left)/r.width*(d.length-1));
    i=Math.max(0,Math.min(d.length-1,i));var p=xy(i);
    cross.setAttribute('x1',p[0]);cross.setAttribute('x2',p[0]);cross.style.display='';
    dot.setAttribute('cx',p[0]);dot.setAttribute('cy',p[1]);dot.style.display='';
    tip.style.display='block';tip.style.left=(p[0]/W*r.width)+'px';tip.style.top=(p[1]/H*r.height)+'px';
    tip.textContent=d[i][0].replace('T',' ').replace('Z',' UTC')+'  |  '+pre+d[i][1].toLocaleString('en-US',{minimumFractionDigits:2,maximumFractionDigits:2});
  });
  svg.addEventListener('mouseleave',function(){tip.style.display='none';cross.style.display='none';dot.style.display='none'});
});
"""


def page(title: str, body: str, active: str = "") -> HTMLResponse:
    def a(href, label, key):
        return '<a href="%s"%s>%s</a>' % (href, ' class="on"' if active == key else "", label)
    nav = ('<nav><span class="brand">Anchorline Capital<small>News-driven pilot - paper trading, real prices</small></span>%s%s%s%s</nav>' % (
        a("/karthik", "Full detail", "k"), a("/anand", "Summary", "a"), a("/family/1", "Family view", "f"), a("/", "Overview", "h")))
    return HTMLResponse("<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
                        "<title>%s - Anchorline pilot</title><style>%s</style>%s%s<main>%s"
                        "<p class=note>Paper money only. Learning exercise, not investment advice. Last updated %s UTC.</p></main>"
                        "<script>%s</script></html>" % (e(title), CSS, nav, tape(), body, db.utcnow().replace("T", " ").replace("Z", ""), JS))


def money(v: Any) -> str:
    return "-" if v is None else "${:,.2f}".format(v)


def pct(v: Any) -> str:
    if v is None:
        return "-"
    return '<span class="%s">%s%.2f%%</span>' % ("up" if v >= 0 else "down", "&#9650; " if v >= 0 else "&#9660; ", abs(v))


def signed_money(v: float) -> str:
    return '<span class="%s">%s%s</span>' % ("up" if v >= 0 else "down", "+" if v >= 0 else "-", "${:,.2f}".format(abs(v)))


def chart(points: List[Any], base: float, share: float = 1.0) -> str:
    pts = [(t, v * share) for t, v in points]
    if len(pts) < 2:
        return "<p class=sub style='color:var(--mute)'>The value chart starts once the system has recorded a few updates.</p>"
    W, H = 900, 240
    vals = [v for _, v in pts] + [base * share]
    lo, hi = min(vals), max(vals)
    rng = (hi - lo) or 1
    y = lambda v: H - 10 - (v - lo) / rng * (H - 24)
    line = " ".join("%.1f,%.1f" % (i * W / (len(pts) - 1), y(v)) for i, (_, v) in enumerate(pts))
    area = "0,%d %s %d,%d" % (H, line, W, H)
    up = pts[-1][1] >= base * share
    col = "#36b37e" if up else "#f0705e"
    by = y(base * share)
    return ("<div class=chart data-pts='%s'><svg viewBox='0 0 %d %d' data-w=%d data-h=%d data-lo=%.4f data-hi=%.4f role=img aria-label='Portfolio value over time'>"
            "<polygon points='%s' fill='%s' opacity='.10'/><line x1=0 x2=%d y1=%.1f y2=%.1f stroke='#8da0b4' stroke-dasharray='4 5' opacity='.6'/>"
            "<polyline points='%s' fill=none stroke='%s' stroke-width=2 stroke-linejoin=round/>"
            "<line class=cross x1=0 x2=0 y1=0 y2=%d stroke='#8da0b4' style='display:none'/><circle class=dot r=4 fill='%s' stroke='#0e1824' stroke-width=2 style='display:none'/>"
            "<text x=4 y=%.1f fill='#8da0b4' font-size=12>start %s</text></svg><div class=tip></div></div>"
            "<small style='color:var(--mute)'>Range %s to %s. Hover for values.</small>") % (
        e(json.dumps([[t, round(v, 2)] for t, v in pts])), W, H, W, H, lo, hi, area, col, W, by, by, line, col, H, col, max(12, by - 6), money(base * share), money(lo), money(hi))


_tape_cache: Dict[str, Any] = {"t": 0.0, "data": {}}


def quotes(extra: List[str] = ()) -> Dict[str, Dict[str, float]]:
    """symbol -> {px, chg} from Alpaca snapshots; cached 60s; {} when unavailable."""
    import time
    syms = sorted(set(config.WATCHLIST) | set(extra))
    if time.time() - _tape_cache["t"] > 60 or not set(syms) <= set(_tape_cache["data"]):
        out: Dict[str, Dict[str, float]] = {}
        try:
            snap = engine.broker().snapshots(syms)
            for s_, d in snap.items():
                px = float((d.get("latestTrade") or {}).get("p") or 0)
                prev = float((d.get("prevDailyBar") or {}).get("c") or 0)
                if px:
                    out[s_] = {"px": px, "chg": (px / prev - 1) * 100 if prev else 0.0}
        except Exception:
            out = _tape_cache["data"]
        _tape_cache.update(t=time.time(), data=out)
    return _tape_cache["data"]


def tkr(sym: str) -> str:
    return "<span class=tkr>%s</span>" % e(sym)


def tape() -> str:
    q = quotes()
    if not q:
        return ""
    items = "".join("<span class=tk><b>%s</b><span class=p>%.2f</span><i class=%s>%s %.2f%%</i></span>" % (
        e(s_), v["px"], "up" if v["chg"] >= 0 else "down", "&#9650;" if v["chg"] >= 0 else "&#9660;", abs(v["chg"]))
        for s_, v in sorted(q.items()))
    return "<div class=tape aria-label='Market ticker, prices delayed'><div class=tape-in>%s%s</div></div>" % (items, items)


def holdings(s: Dict[str, Any]) -> str:
    """Chips for open positions with live result since entry."""
    if not s["open"]:
        return ""
    q = quotes([t["symbol"] for t in s["open"]])
    chips = ""
    for t in s["open"]:
        px = q.get(t["symbol"], {}).get("px")
        res = ""
        if px and t["entry_price"]:
            res = pct((px / t["entry_price"] - 1) * 100)
        chips += "<div class=chip>%s<div class=px>%s</div><small>%s since entry</small></div>" % (
            tkr(t["symbol"]), money(px) if px else "pending", res or "-")
    return "<h2>Holding now</h2><div class=chips>%s</div>" % chips


state_html_marker = None


def hero(s: Dict[str, Any], share: float = 1.0, who: str = "Portfolio value") -> str:
    eq = s["equity"] * share
    start = s["start"] * share
    chg = eq - start
    ret = (s["equity"] / s["start"] - 1) * 100 if s["start"] else 0
    arrow = "&#9650;" if chg >= 0 else "&#9660;"
    return ("<section class=hero><div><div class=label>%s</div><div class=big>%s</div>"
            "<div class='delta %s'>%s %s (%.2f%%) since the pilot began</div></div><div>%s</div></section>") % (
        e(who), money(eq), "up" if chg >= 0 else "down", arrow, money(abs(chg)), abs(ret), chart(s["curve"], s["start"], share))


def strip(s: Dict[str, Any]) -> str:
    n = len(s["closed"])
    items = [("Cash", money(s["cash"])), ("Completed trades", "%d <small style='color:var(--mute);font-size:13px'>of 20 wanted</small>" % n),
             ("Win rate", ("%.0f%%" % (100 * s["wins"] / n)) if n else "-"), ("Open positions", str(len(s["open"])))]
    return "<div class=strip>%s</div>" % "".join("<div><div class=k>%s</div><div class=v>%s</div></div>" % (k, v) for k, v in items)


def state() -> Dict[str, Any]:
    try:
        a = engine.broker().account()
        equity, cash = float(a["equity"]), float(a["cash"])
        live = True
    except Exception:
        s = db.one("SELECT * FROM snapshots ORDER BY id DESC LIMIT 1")
        equity, cash, live = (s["equity"], s["cash"], False) if s else (0.0, 0.0, False)
    snaps = db.q("SELECT ts, equity FROM snapshots ORDER BY id")
    start = snaps[0]["equity"] if snaps else (equity or 100000.0)
    closed = db.q("SELECT * FROM trades WHERE status='closed' ORDER BY id")
    wins = sum(1 for t in closed if (t["pnl"] or 0) > 0)
    open_t = db.q("SELECT * FROM trades WHERE status IN ('open','pending_entry','pending_exit') ORDER BY id")
    return {"equity": equity, "cash": cash, "live": live, "start": 100000.0 if start == 0 else start,
            "curve": [(s["ts"], s["equity"]) for s in snaps][-600:], "closed": closed, "wins": wins, "open": open_t}



@app.get("/healthz")
def healthz():
    return {"ok": True, "time": db.utcnow()}


@app.get("/", response_class=HTMLResponse)
def home():
    s = state()
    body = hero(s) + strip(s) + """<h2>Choose a view</h2><p class=sub>Each view reads the same live paper account.</p>
<dl class=dl><dt><a href="/karthik">Full detail</a></dt><dd>Every trade with its reason and news link, the daily cost of running the system, source trust, rules and emails.</dd>
<dt><a href="/family/1">Family view</a></dt><dd>One client family's share of the portfolio. Families 1 to 14 are at /family/1 ... /family/14.</dd>
<dt><a href="/anand">Summary</a></dt><dd>How the portfolio is doing overall, in one page.</dd></dl>"""
    return page("Overview", body, "h")


@app.get("/anand", response_class=HTMLResponse)
def anand():
    s = state()
    last = db.q("SELECT * FROM trades WHERE status='closed' ORDER BY id DESC LIMIT 6")
    rows = "".join("<tr><td>%s</td><td class=num>%s</td><td class=num>%s</td></tr>" % (tkr(t["symbol"]), pct(t["pnl_pct"]), signed_money(t["pnl"] or 0)) for t in last)
    best = max(s["closed"], key=lambda t: t["pnl_pct"] if t["pnl_pct"] is not None else -999, default=None)
    worst = min(s["closed"], key=lambda t: t["pnl_pct"] if t["pnl_pct"] is not None else 999, default=None)
    body = hero(s, who="Portfolio value") + strip(s) + holdings(s)
    if best:
        body += "<h2>Best and worst trade</h2><p>Best: %s %s &nbsp; Worst: %s %s</p>" % (tkr(best["symbol"]), pct(best["pnl_pct"]), tkr(worst["symbol"]), pct(worst["pnl_pct"]))
    body += "<h2>Latest completed trades</h2><div class=wrap><table><tr><th>Stock</th><th class=num>Result</th><th class=num>Profit or loss</th></tr>%s</table></div>" % (
        rows or "<tr><td colspan=3>No completed trades yet. The first ones appear after the market opens.</td></tr>")
    return page("Summary", body, "a")


@app.get("/family/{n}", response_class=HTMLResponse)
def family(n: int):
    fams = list(config.families().items())
    if n < 1 or n > len(fams):
        raise HTTPException(404, "unknown family")
    name, share = fams[n - 1]
    s = state()
    body = hero(s, share, "%s - %.2f%% of the portfolio" % (name, share * 100)) + strip({**s, "cash": s["cash"] * share}) + holdings(s)
    rows = "".join("<tr><td>%s</td><td class=num>%.1f</td><td>%s</td><td>%s</td></tr>" % (
        tkr(t["symbol"]), (t["qty"] or 0) * share, e(t["entry_date"] or "pending"), e(t["news_title"] or "")) for t in s["open"])
    body += "<h2>What we hold for you now</h2><p class=sub>Your family's pro-rata share of each position.</p><div class=wrap><table><tr><th>Stock</th><th class=num>Your shares</th><th>Bought</th><th>Because of</th></tr>%s</table></div>" % (
        rows or "<tr><td colspan=4>Nothing held right now.</td></tr>")
    rows = "".join("<tr><td>%s</td><td class=num>%s</td><td class=num>%s</td></tr>" % (tkr(t["symbol"]), pct(t["pnl_pct"]), signed_money((t["pnl"] or 0) * share)) for t in reversed(s["closed"]))
    body += "<h2>Completed trades</h2><p class=sub>Your family's share of each profit or loss.</p><div class=wrap><table><tr><th>Stock</th><th class=num>Result</th><th class=num>Your gain or loss</th></tr>%s</table></div>" % (
        rows or "<tr><td colspan=3>None yet.</td></tr>")
    body += "<p class=note style='margin-top:20px'>Other families: %s</p>" % " ".join('<a href="/family/%d">%d</a>' % (i + 1, i + 1) for i in range(len(fams)))
    return page(name, body, "f")


def table(head: str, rows: str, empty_cols: int, empty: str) -> str:
    return "<div class=wrap><table>%s%s</table></div>" % (head, rows or "<tr><td colspan=%d>%s</td></tr>" % (empty_cols, e(empty)))


@app.get("/karthik", response_class=HTMLResponse)
def karthik():
    s = state()
    r = rules_mod.get()
    body = hero(s) + strip(s) + holdings(s)
    if not s["live"]:
        body += "<p class=warn>The broker could not be reached. Showing the last stored values.</p>"
    trades = db.q("SELECT * FROM trades WHERE status!='cancelled' ORDER BY id DESC")
    rows = ""
    for t in trades:
        rows += ("<tr class=main><td>%d</td><td>%s</td><td><span class='pill %s'>%s</span></td><td class=num>%s</td><td class=num>%s<br><small style='color:var(--mute)'>%s</small></td>"
                 "<td class=num>%s<br><small style='color:var(--mute)'>%s</small></td><td class=num>%s</td></tr>"
                 "<tr class=why><td></td><td colspan=6><b>Why:</b> %s<br><b>News:</b> <a href='%s' target=_blank rel=noopener>%s</a> <span style='color:var(--mute)'>(%s, confidence %.2f)</span></td></tr>") % (
            t["id"], tkr(t["symbol"]), "open" if t["status"] != "closed" else "", e(t["status"].replace("_", " ")), "%g" % (t["qty"] or 0),
            money(t["entry_price"]), e(t["entry_date"] or ""), money(t["exit_price"]), e(t["exit_reason"] or ""),
            pct(t["pnl_pct"]) if t["pnl_pct"] is not None else "-", e(t["reason"] or ""), e(t["news_url"] or "#"),
            e((t["news_title"] or "")[:140]), e(t["news_source"] or ""), t["confidence"] or 0)
    body += "<h2>Every trade, with its reason and news source</h2><p class=sub>Newest first. Each reason links to the article or filing that triggered it.</p>"
    body += table("<tr><th>#</th><th>Stock</th><th>Status</th><th class=num>Qty</th><th class=num>Entry</th><th class=num>Exit</th><th class=num>Result</th></tr>", rows, 7, "No trades yet. The first decision round runs when the US market opens.")
    cost = db.q("SELECT day, SUM(in_tok) i, SUM(out_tok) o, SUM(cost) c, COUNT(*) n FROM llm_costs GROUP BY day ORDER BY day DESC")
    rows = "".join("<tr><td>%s</td><td class=num>%d</td><td class=num>%d</td><td class=num>%d</td><td class=num>%s</td><td class=num>%s</td></tr>" % (
        e(c["day"]), c["n"], c["i"], c["o"], money(c["c"]), money(c["c"] + config.DAILY_INFRA_COST_USD)) for c in cost)
    body += "<h2>Daily cost of running the system</h2><p class=sub>Language model usage per day. Hosting is on a free plan (configured at %s a day). Model: %s.</p>" % (money(config.DAILY_INFRA_COST_USD), e(config.LLM_MODEL))
    body += table("<tr><th>Day (UTC)</th><th class=num>Model calls</th><th class=num>Input tokens</th><th class=num>Output tokens</th><th class=num>Model cost</th><th class=num>Total per day</th></tr>", rows, 6, "No model calls yet.")
    st = news.source_stats()
    rows = "".join("<tr><td>%s</td><td class=num>%.2f</td><td class=num>%d wins, %d losses</td><td class=num>%s</td></tr>" % (
        e(n), v["reliability"], v["wins"], v["losses"], pct(v["avg_pnl_pct"])) for n, v in sorted(st.items(), key=lambda kv: -kv[1]["reliability"]))
    body += "<h2>How much each news source is trusted</h2><p class=sub>Updated after every closed trade. Sources that keep leading to losses count for less.</p>"
    body += table("<tr><th>Source</th><th class=num>Trust score</th><th class=num>Record</th><th class=num>Average result</th></tr>", rows, 4, "Learning starts after the first closed trade.")
    body += "<h2>Rules in force</h2><dl class=dl>%s</dl>" % "".join("<dt>%s</dt><dd>%s</dd>" % (e(k.replace("_", " ")), e(", ".join(v) if isinstance(v, list) and v else ("none" if isinstance(v, list) else str(v)))) for k, v in r.items())
    rl = db.q("SELECT * FROM rules_log ORDER BY id DESC LIMIT 20")
    rows = "".join("<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>" % (e(x["ts"]), e(x["origin"]), e(x["applied"] or ""), e(x["rejected"] or "")) for x in rl)
    body += "<h2>Changes to the pilot's conditions</h2>" + table("<tr><th>When</th><th>From</th><th>Applied</th><th>Not applied</th></tr>", rows, 4, "None yet.")
    em = db.q("SELECT * FROM emails ORDER BY id DESC LIMIT 20")
    n_other = db.one("SELECT COUNT(*) c FROM emails WHERE sender='(other sender)'")["c"]
    rows = "".join("<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>" % (e(x["ts"]), e(x["sender"]), e(x["subject"]), e(x["action"])) for x in em if x["sender"] != "(other sender)")
    body += "<h2>Emails received</h2><p class=sub>Only mail from the supervisor is opened. %d other messages were counted and ignored without being read.</p>" % n_other
    body += table("<tr><th>When</th><th>From</th><th>Subject</th><th>Handled as</th></tr>", rows, 4, "No supervisor emails yet.")
    runs = db.q("SELECT ts,kind,summary FROM runs ORDER BY id DESC LIMIT 40")
    rows = "".join("<tr><td style='white-space:nowrap'>%s</td><td>%s</td><td>%s</td></tr>" % (e(x["ts"]), e(x["kind"]), e(x["summary"] or "")) for x in runs)
    body += "<h2>Decision log</h2><p class=sub>Includes quiet days, with the reason nothing was done.</p>" + table("<tr><th>When (UTC)</th><th>Type</th><th>What happened</th></tr>", rows, 3, "Nothing logged yet.")
    return page("Full detail", body, "k")


@app.get("/api/state")
def api_state():
    s = state()
    return JSONResponse({k: s[k] for k in ("equity", "cash", "live", "start")} | {"completed": len(s["closed"]), "open": len(s["open"])})
