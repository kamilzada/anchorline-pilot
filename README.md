# Anchorline Capital - News-Driven Pilot (paper trading)

Autonomous US-stock paper trader: reads public news/filings, asks an LLM for trades, enforces risk rules in code,
emails a daily report, obeys rule-change emails from the supervisor, and serves three dashboards.
**Paper account only** - `broker.py` refuses any base URL other than `paper-api.alpaca.markets`.

## How it works
| Piece | File | Notes |
|---|---|---|
| News | `news.py` | RSS/Atom: SEC 8-K, Fed, CNBC, MarketWatch, Google News, Yahoo per-ticker (40 large caps). Ranked by source reliability x recency. |
| Decisions | `engine.py` | LLM must cite a news id for every buy. Code then enforces: confidence, allowed tickers, 1 position/stock, daily trade cap, tradable US equity, size via `rules.buy_qty`. |
| Risk | `rules.py` | <=10% per stock (2% buffer), cash reserve (never negative), sold within 3 trading days (entry day = day 1, forced out by 15:20 ET on day 3), take-profit / stop-loss. |
| Learning | `news.py` | After each closed trade the triggering source gets a win/loss; reliability = (wins+1)/(n+2). Low-trust sources sink in the ranking and the LLM sees the scores. |
| Email | `mailer.py` | Daily report 08:15 ET (= 18:45 IST, before the 20:00 IST open), also on quiet days with the reason. Inbox polled every 3 min; only `INSTRUCTION_SENDER` (with SPF/DKIM pass) can change rules. Others are logged and ignored. |
| Dashboard | `app.py` | `/karthik` (all trades, reasons, news links, daily cost, source trust, rules, emails, decision log), `/family/1..14`, `/anand`. |
| Schedule | `scheduler.py` | Decision rounds 09:40, 12:30, 14:30 ET; exit monitor every 10 min; news hourly. |

## Run locally
```bash
python3 -m venv .venv && . .venv/bin/activate && pip install -r requirements.txt
cp .env.example .env   # fill in, then: set -a; . ./.env; set +a
pytest -q
uvicorn anchorline.app:app --port 8000
```

## Deploy (must run 24/7 - free tiers that sleep will miss trades)
Any host that runs the Dockerfile with a persistent disk mounted at `/data` (Render paid web service, Railway, Fly.io).
Set the variables from `.env.example` as secrets. Health check: `/healthz`. Keep ONE instance only.

## Secrets
Never commit `.env`. Share the Alpaca key pair with the assessors only in the form they send.

Not investment advice. Learning exercise.

## Free setup (no paid plan)
- **LLM:** free Gemini key from aistudio.google.com/apikey -> `GEMINI_API_KEY`, `LLM_PROVIDER=gemini`.
- **Host:** Render free web service (Docker). It sleeps when idle, so add a free monitor (cron-job.org or UptimeRobot) that
  requests `/healthz` every 5 minutes. Free hosts lose local disk on restart, so history is backed up to Supabase every 5 min
  and restored at boot. In a free Supabase project run once in the SQL editor:
  ```sql
  create table db_backup(id int primary key, ts text, data text);
  alter table db_backup enable row level security;
  ```
  then set `SUPABASE_URL` and `SUPABASE_SERVICE_KEY` (the service_role key, secret) on the host.
