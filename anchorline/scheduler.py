"""All times US/Eastern (DST-aware). 19:00 IST ~ 08:30 ET; the US market opens 20:00 IST."""
from __future__ import annotations

import datetime as dt
import logging
import time
import traceback
from zoneinfo import ZoneInfo

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

from . import backup, config, db, engine, llm, mailer, news

log = logging.getLogger("anchorline")
ET = ZoneInfo("America/New_York")


def safe(name, fn, *a):
    def run():
        try:
            fn(*a)
        except Exception as e:
            db.log_run("error", "%s crashed: %s" % (name, e), traceback.format_exc()[-1500:])
    run.__name__ = name
    return run


def report_job():
    today = engine.today_et()
    if today.isoformat() in engine.trading_days(today, today):
        mailer.send_daily_report()


def selfcheck():
    """Logged to the decision log so problems with keys/hosts show up immediately (no secrets printed)."""
    out = []
    try:
        a = engine.broker().account()
        out.append("broker ok (equity %.0f)" % float(a["equity"]))
    except Exception as e:
        out.append("broker FAILED: %s" % str(e)[:80])
    r = llm.ask_json("selfcheck", "Reply with only JSON.", 'Return {"ok": true}', max_tokens=50)
    out.append("llm ok (%s)" % config.LLM_PROVIDER if r else "llm FAILED (see llm_error)")
    try:
        import imaplib, smtplib
        if not config.MAIL_WEBHOOK_URL:
            s = smtplib.SMTP_SSL(config.SMTP_HOST, 465, timeout=20); s.login(config.EMAIL_ADDRESS, config.EMAIL_APP_PASSWORD); s.quit()
        m = imaplib.IMAP4_SSL(config.IMAP_HOST, timeout=20); m.login(config.EMAIL_ADDRESS, config.EMAIL_APP_PASSWORD); m.logout()
        out.append("inbox login ok; sending via %s" % ("web relay" if config.MAIL_WEBHOOK_URL else "SMTP"))
    except Exception as e:
        out.append("email login FAILED: %s" % str(e)[:80])
    out.append("backup ok" if backup.save() else "backup off/failed")
    db.log_run("selfcheck", "; ".join(out))


def catchup():
    """Free hosts sleep. On every (re)start, run whatever should already have happened today."""
    time.sleep(20)
    selfcheck()
    now = dt.datetime.now(ET)
    today = now.date()
    if today.isoformat() not in engine.trading_days(today, today):
        return
    mins = now.hour * 60 + now.minute
    if mins >= 8 * 60 + 15 and mins < 16 * 60 and db.kv_get("last_report_day") != today.isoformat():
        mailer.send_daily_report()
    if engine.is_market_open():
        engine.monitor_exits()
        start = now.replace(hour=9, minute=30, second=0).astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        if mins >= 9 * 60 + 40 and not db.one("SELECT id FROM runs WHERE kind='plan' AND summary LIKE 'Round%' AND ts>=?", (start,)):
            engine.plan_and_trade("catch-up")


def build() -> BackgroundScheduler:
    s = BackgroundScheduler(timezone="America/New_York",
                            job_defaults={"misfire_grace_time": 3600, "coalesce": True, "max_instances": 1})
    wk = "mon-fri"
    s.add_job(safe("ingest", news.ingest), CronTrigger(day_of_week=wk, hour="*/1", minute=5), id="ingest")
    s.add_job(safe("report", report_job), CronTrigger(day_of_week=wk, hour=8, minute=15), id="report")
    for i, (h, m) in enumerate([(9, 40), (10, 45), (11, 45), (12, 45), (13, 45)]):
        s.add_job(safe("plan%d" % i, engine.plan_and_trade, "%02d:%02d" % (h, m)),
                  CronTrigger(day_of_week=wk, hour=h, minute=m), id="plan%d" % i)
    s.add_job(safe("monitor", engine.monitor_exits), CronTrigger(day_of_week=wk, hour="9-15", minute="*/10"), id="monitor")
    s.add_job(safe("monitor_late", engine.monitor_exits), CronTrigger(day_of_week=wk, hour=15, minute="22,35,45"), id="monitor_late")
    s.add_job(safe("backup", backup.save), "interval", minutes=5, id="backup")
    s.add_job(safe("inbox", mailer.poll_inbox), "interval", minutes=3, id="inbox")
    s.add_job(safe("catchup", catchup), "date", run_date=dt.datetime.now(ET) + dt.timedelta(seconds=30), id="catchup")
    return s
