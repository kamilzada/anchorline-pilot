"""Settings from environment variables. Nothing secret lives in the repo."""
from __future__ import annotations

import json
import os


def env(key: str, default: str = "") -> str:
    return os.environ.get(key, default).strip()


ALPACA_KEY = env("ALPACA_KEY")
ALPACA_SECRET = env("ALPACA_SECRET")
ALPACA_BASE = env("ALPACA_BASE", "https://paper-api.alpaca.markets")
ALPACA_DATA = env("ALPACA_DATA", "https://data.alpaca.markets")

ANTHROPIC_API_KEY = env("ANTHROPIC_API_KEY")
GEMINI_API_KEY = env("GEMINI_API_KEY")
LLM_PROVIDER = env("LLM_PROVIDER") or ("gemini" if env("GEMINI_API_KEY") else "anthropic")
LLM_MODEL = env("LLM_MODEL") or ("gemini-2.5-flash" if LLM_PROVIDER == "gemini" else "claude-sonnet-5-5")
SUPABASE_URL = env("SUPABASE_URL").rstrip("/")
SUPABASE_SERVICE_KEY = env("SUPABASE_SERVICE_KEY")
LLM_PRICE_IN = float(env("LLM_PRICE_IN", "0.0" if LLM_PROVIDER == "gemini" else "3.0"))
LLM_PRICE_OUT = float(env("LLM_PRICE_OUT", "0.0" if LLM_PROVIDER == "gemini" else "15.0"))

EMAIL_ADDRESS = env("EMAIL_ADDRESS")
EMAIL_APP_PASSWORD = env("EMAIL_APP_PASSWORD")
SMTP_HOST = env("SMTP_HOST", "smtp.gmail.com")
IMAP_HOST = env("IMAP_HOST", "imap.gmail.com")
MAIL_WEBHOOK_URL = env("MAIL_WEBHOOK_URL")
MAIL_WEBHOOK_TOKEN = env("MAIL_WEBHOOK_TOKEN")
REPORT_TO = env("REPORT_TO", "squad_1@pg27.mesaschool.co")
INSTRUCTION_SENDER = env("INSTRUCTION_SENDER", REPORT_TO).lower()

PILOT_END = env("PILOT_END", "2026-12-18")  # last trading day of the pilot window
SEC_USER_AGENT = env("SEC_USER_AGENT", "AnchorlinePilot contact@example.com")
DB_PATH = env("DB_PATH", "data/anchorline.db")
DAILY_INFRA_COST_USD = float(env("DAILY_INFRA_COST_USD", "0") or 0)

# Liquid large caps we follow per-ticker (the LLM may still pick others it sees in headlines).
WATCHLIST = [
    "AAPL", "MSFT", "NVDA", "AMZN", "GOOGL", "META", "TSLA", "AVGO", "AMD", "NFLX",
    "JPM", "BAC", "GS", "V", "MA", "XOM", "CVX", "UNH", "LLY", "JNJ", "PFE", "MRK",
    "WMT", "COST", "HD", "NKE", "DIS", "BA", "CAT", "GE", "INTC", "MU", "ORCL", "CRM",
    "ADBE", "QCOM", "UBER", "PYPL", "COIN", "PLTR",
]


def families() -> dict:
    raw = env("FAMILIES")
    if raw:
        try:
            d = json.loads(raw)
            if d:
                return {str(k): float(v) for k, v in d.items()}
        except Exception:
            pass
    return {"Family %d" % i: 1 / 14 for i in range(1, 15)}
