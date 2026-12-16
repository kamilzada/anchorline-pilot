"""All times US/Eastern (DST-aware). 19:00 IST ~ 08:30 ET; the US market opens 20:00 IST."""
from __future__ import annotations

import logging
import traceback

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

from . import backup, config, db, engine, mailer, news

log = logging.getLogger("anchorline")


def safe(name, fn, *a):
    def run():
        try:
            fn(*a)
        except Exception as e:
            db.log_run("error", "%s crashed: %s" % (name, e), traceback.format_exc()[-1500:])
    run.__name__ = name
    return run


def report_job():
    # Skip weekends/holidays: only report on days the market is open.
    today = engine.today_et()
    if today.isoformat() in engine.trading_days(today, today):
        mailer.send_daily_report()


def build() -> BackgroundScheduler:
    s = BackgroundScheduler(timezone="America/New_York")
    wk = "mon-fri"
    s.add_job(safe("ingest", news.ingest), CronTrigger(day_of_week=wk, hour="*/1", minute=5), id="ingest")
    s.add_job(safe("report", report_job), CronTrigger(day_of_week=wk, hour=8, minute=15), id="report")
    s.add_job(safe("plan_open", engine.plan_and_trade, "open"), CronTrigger(day_of_week=wk, hour=9, minute=40), id="plan_open")
    s.add_job(safe("plan_mid", engine.plan_and_trade, "midday"), CronTrigger(day_of_week=wk, hour=12, minute=30), id="plan_mid")
    s.add_job(safe("plan_pm", engine.plan_and_trade, "afternoon"), CronTrigger(day_of_week=wk, hour=14, minute=30), id="plan_pm")
    s.add_job(safe("monitor", engine.monitor_exits), CronTrigger(day_of_week=wk, hour="9-15", minute="*/10"), id="monitor")
    s.add_job(safe("monitor_late", engine.monitor_exits), CronTrigger(day_of_week=wk, hour=15, minute="22,35,45"), id="monitor_late")
    s.add_job(safe("backup", backup.save), "interval", minutes=5, id="backup")
    s.add_job(safe("inbox", mailer.poll_inbox), "interval", minutes=3, id="inbox")
    return s
