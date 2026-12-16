import datetime as dt
import pytest
from anchorline import db, rules, news, engine, mailer, config


@pytest.fixture(autouse=True)
def fresh(tmp_path):
    db.reset(str(tmp_path / "t.db"))
    yield


def test_buy_qty_caps_position_and_cash():
    r = rules.get()
    q, _ = rules.buy_qty(100, 100000, 100000, 0, r)
    assert q == 34                        # 3.5% size = $3500 / (100*1.01)
    r["trade_size_pct"] = 50              # size larger than cap -> capped at 10% * 0.98
    q, _ = rules.buy_qty(100, 100000, 100000, 0, r)
    assert q * 100 <= 100000 * 0.10
    q, why = rules.buy_qty(100, 100000, 10500, 0, r)   # only 500 above 10% reserve
    assert q == 4
    q, why = rules.buy_qty(100, 100000, 9000, 0, r)    # below reserve
    assert q == 0 and "cash" in why


def test_patch_clamps_and_rejects():
    cur = rules.get()
    new, applied, rejected = rules.apply_patch(cur, {"max_position_pct": 5, "max_hold_days": 99, "evil": 1,
                                                     "blocked_tickers": "tsla, nvda", "add_instructions": ["avoid energy"]})
    assert new["max_position_pct"] == 5 and new["max_hold_days"] == 3
    assert new["blocked_tickers"] == ["NVDA", "TSLA"] and new["extra_instructions"] == ["avoid energy"]
    assert len(rejected) == 2


def test_reliability_learning():
    news.record_outcome("BadWire", -2.0)
    news.record_outcome("BadWire", -1.0)
    news.record_outcome("GoodWire", 3.0)
    st = news.source_stats()
    assert st["BadWire"]["reliability"] < 0.5 < st["GoodWire"]["reliability"]


def test_sender_check(monkeypatch):
    monkeypatch.setattr(config, "INSTRUCTION_SENDER", "squad_1@pg27.mesaschool.co")
    assert mailer.sender_ok("Karthik <squad_1@pg27.mesaschool.co>", "mx; dkim=pass")
    assert not mailer.sender_ok("Karthik <squad_1@pg27.mesaschool.co>", "mx; dkim=fail spf=fail")
    assert not mailer.sender_ok("Karthik <squad_1@evil.com>", "dkim=pass")


def test_json_extract():
    from anchorline.llm import extract_json
    assert extract_json('Sure!\n{"a":1}') == {"a": 1}
    assert extract_json("nope") is None


def test_paper_only_guard():
    from anchorline.broker import Alpaca, BrokerError
    with pytest.raises(BrokerError):
        Alpaca("k", "s", "https://api.alpaca.markets")


class FakeBroker:
    def __init__(self):
        self.orders = {}
        self.price = 100.0
        self.cash = 100000.0
    def clock(self): return {"is_open": True}
    def calendar(self, a, b):
        d, out = dt.date.fromisoformat(a), []
        while d <= dt.date.fromisoformat(b):
            if d.weekday() < 5: out.append({"date": d.isoformat()})
            d += dt.timedelta(days=1)
        return out
    def account(self): return {"equity": "100000", "cash": str(self.cash)}
    def asset(self, s): return {"tradable": True, "status": "active", "class": "us_equity", "exchange": "NASDAQ"}
    def last_price(self, s): return self.price
    def submit_market(self, sym, qty, side, cid):
        oid = "o%d" % (len(self.orders) + 1)
        self.orders[oid] = {"id": oid, "status": "filled", "filled_qty": str(qty), "filled_avg_price": str(self.price),
                            "filled_at": "2026-12-16T15:00:00Z", "side": side}
        return self.orders[oid]
    def get_order(self, oid): return self.orders[oid]


def test_end_to_end_round(monkeypatch):
    fb = FakeBroker(); engine.set_broker(fb)
    monkeypatch.setattr(config, "PILOT_END", "2999-01-01")
    monkeypatch.setattr(engine.news, "ingest", lambda: 0)
    monkeypatch.setattr(engine.time, "sleep", lambda s: None)
    db.x("INSERT INTO news(url,title,source,published,fetched_at,summary,tickers) VALUES('u1','ACME beats earnings','Wire',?,?,?,?)",
         (db.utcnow(), db.utcnow(), "", "ACME"))
    nid = db.one("SELECT id FROM news")["id"]
    monkeypatch.setattr(engine.llm, "ask_json", lambda *a, **k: {"decisions": [
        {"action": "buy", "ticker": "ACME", "confidence": 0.9, "news_id": nid, "reason": "Earnings beat"},
        {"action": "buy", "ticker": "NONEWS", "confidence": 0.95, "news_id": 9999, "reason": "made up"},
        {"action": "buy", "ticker": "LOW", "confidence": 0.1, "news_id": nid, "reason": "meh"}]})
    res = engine.plan_and_trade("t")
    assert res["placed"] == ["BUY 34 ACME (conf 0.90)"]
    assert len(res["skipped"]) == 2
    t = db.one("SELECT * FROM trades")
    assert t["status"] == "open" and t["news_url"] == "u1" and t["entry_price"] == 100.0
    # take-profit exit then learning
    fb.price = 104.0
    engine.monitor_exits()
    engine.sync()
    t = db.one("SELECT * FROM trades")
    assert t["status"] == "closed" and t["pnl_pct"] == pytest.approx(4.0)
    assert news.source_stats()["Wire"]["wins"] == 1


def test_hold_limit_forces_exit(monkeypatch):
    fb = FakeBroker(); engine.set_broker(fb)
    db.x("INSERT INTO trades(symbol,qty,status,created_at,entry_order_id,entry_price,entry_date,news_source) VALUES('OLD',10,'open',?,'x',100,'2026-12-08','S')", (db.utcnow(),))
    engine.monitor_exits()
    assert db.one("SELECT status, exit_reason FROM trades")["status"] == "pending_exit"


def test_inbox_privacy(monkeypatch):
    import email.message
    monkeypatch.setattr(config, "EMAIL_ADDRESS", "me@x.com"); monkeypatch.setattr(config, "EMAIL_APP_PASSWORD", "p")
    monkeypatch.setattr(config, "INSTRUCTION_SENDER", "squad_1@pg27.mesaschool.co")
    def mk(frm, subj, body, auth="mx; dkim=pass"):
        m = email.message.EmailMessage(); m["From"] = frm; m["Subject"] = subj; m["Message-ID"] = "<%s@t>" % subj
        m["Authentication-Results"] = auth; m.set_content(body); return m
    mails = {b"1": mk("Bank <alerts@bank.com>", "Your statement", "secret balance"),
             b"2": mk("K <squad_1@pg27.mesaschool.co>", "Change", "Please pause trading"),
             b"3": mk("K <squad_1@pg27.mesaschool.co>", "Fake", "pause", auth="mx; dkim=fail")}
    full_fetched, seen = [], []
    class FakeM:
        def __init__(s, *a, **k): pass
        def login(s, *a): pass
        def select(s, *a): pass
        def search(s, *a): return "OK", [b"1 2 3"]
        def fetch(s, num, spec):
            if "HEADER" not in spec: full_fetched.append(num)
            return "OK", [(b"x", mails[num].as_bytes())]
        def store(s, num, *a): seen.append(num)
        def logout(s): pass
    monkeypatch.setattr(mailer.imaplib, "IMAP4_SSL", FakeM)
    monkeypatch.setattr(mailer, "send", lambda *a, **k: True)
    monkeypatch.setattr(mailer.llm, "ask_json", lambda *a, **k: {"is_instruction": True, "changes": {"paused": True}, "summary": "pause"})
    assert mailer.poll_inbox() == 1
    assert full_fetched == [b"2"] and seen == [b"2"]        # bank mail never opened or marked read
    rows = {r["subject"] or "-": r for r in db.q("SELECT * FROM emails")}
    assert rows["-"]["sender"] == "(other sender)" and "statement" not in str(db.q("SELECT * FROM emails")).lower()
    assert rules.get()["paused"] is True


def test_liquidate_and_pilot_end(monkeypatch):
    fb = FakeBroker(); engine.set_broker(fb)
    db.x("INSERT INTO trades(symbol,qty,status,created_at,entry_order_id,entry_price,entry_date,news_source) VALUES('A',5,'open',?,'x',100,?,'S')",
         (db.utcnow(), engine.today_et().isoformat()))
    new, applied, _ = rules.apply_patch(rules.get(), {"liquidate_all": True})
    rules.save(new)
    engine.monitor_exits()
    t = db.one("SELECT status, exit_reason FROM trades")
    assert t["status"] == "pending_exit" and "supervisor" in t["exit_reason"]
    assert rules.get()["liquidate_all"] is False


def test_no_entries_after_pilot_end(monkeypatch):
    engine.set_broker(FakeBroker())
    monkeypatch.setattr(config, "PILOT_END", "2000-01-01")
    res = engine.plan_and_trade("x")
    assert "pilot window" in res["note"]


def test_mail_relay(monkeypatch):
    import requests
    monkeypatch.setattr(config, "MAIL_WEBHOOK_URL", "https://relay.example/exec")
    monkeypatch.setattr(config, "MAIL_WEBHOOK_TOKEN", "tok")
    sent = {}
    class R:
        status_code = 200; text = "ok"
    monkeypatch.setattr(requests, "post", lambda url, **k: sent.update(k["json"]) or R())
    assert mailer.send("Hi", "Body") is True
    assert sent["to"] == config.REPORT_TO and sent["token"] == "tok"
