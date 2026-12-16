"""LLM wrapper: JSON answers, token cost logging."""
from __future__ import annotations

import datetime as dt
import json
import re
from typing import Any, Dict, Optional

from . import config, db

_client = None


def _get_client():
    global _client
    if _client is None:
        import anthropic
        _client = anthropic.Anthropic(api_key=config.ANTHROPIC_API_KEY)
    return _client


def extract_json(text: str) -> Optional[Dict[str, Any]]:
    text = text.strip()
    try:
        return json.loads(text)
    except ValueError:
        pass
    m = re.search(r"\{.*\}", text, re.S)
    if m:
        try:
            return json.loads(m.group(0))
        except ValueError:
            return None
    return None


def ask_json(purpose: str, system: str, user: str, max_tokens: int = 2500) -> Optional[Dict[str, Any]]:
    """Returns parsed JSON or None on any failure (callers must treat None as 'do nothing')."""
    try:
        resp = _get_client().messages.create(
            model=config.LLM_MODEL, max_tokens=max_tokens, system=system,
            messages=[{"role": "user", "content": user}],
        )
        text = "".join(b.text for b in resp.content if getattr(b, "type", "") == "text")
        it, ot = resp.usage.input_tokens, resp.usage.output_tokens
        cost = it / 1e6 * config.LLM_PRICE_IN + ot / 1e6 * config.LLM_PRICE_OUT
        now = dt.datetime.now(dt.timezone.utc)
        db.x("INSERT INTO llm_costs(ts,day,purpose,in_tok,out_tok,cost) VALUES(?,?,?,?,?,?)",
             (db.utcnow(), now.strftime("%Y-%m-%d"), purpose, it, ot, cost))
        return extract_json(text)
    except Exception as e:  # network, auth, quota...
        db.log_run("llm_error", "%s failed: %s" % (purpose, e))
        return None
