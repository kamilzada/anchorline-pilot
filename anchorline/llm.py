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


def _call_gemini(system: str, user: str, max_tokens: int):
    import requests
    models = [config.LLM_MODEL] + [m for m in ("gemini-2.5-flash", "gemini-2.0-flash", "gemini-flash-latest") if m != config.LLM_MODEL]
    r = None
    for m in models:
        r = requests.post(
            "https://generativelanguage.googleapis.com/v1beta/models/%s:generateContent" % m,
            headers={"x-goog-api-key": config.GEMINI_API_KEY, "Content-Type": "application/json"},
            json={"systemInstruction": {"parts": [{"text": system}]},
                  "contents": [{"role": "user", "parts": [{"text": user}]}],
                  "generationConfig": {"maxOutputTokens": max_tokens * 4, "temperature": 0.2,
                                       "responseMimeType": "application/json"}},
            timeout=90)
        if r.status_code not in (400, 404):  # 400/404 = unknown model name -> try the next
            break
    r.raise_for_status()
    d = r.json()
    text = "".join(p.get("text", "") for p in d["candidates"][0]["content"]["parts"])
    u = d.get("usageMetadata", {})
    return text, u.get("promptTokenCount", 0), u.get("candidatesTokenCount", 0)


def _call_anthropic(system: str, user: str, max_tokens: int):
    resp = _get_client().messages.create(
        model=config.LLM_MODEL, max_tokens=max_tokens, system=system,
        messages=[{"role": "user", "content": user}])
    text = "".join(b.text for b in resp.content if getattr(b, "type", "") == "text")
    return text, resp.usage.input_tokens, resp.usage.output_tokens


def ask_json(purpose: str, system: str, user: str, max_tokens: int = 2500) -> Optional[Dict[str, Any]]:
    """Returns parsed JSON or None on any failure (callers must treat None as 'do nothing')."""
    try:
        call = _call_gemini if config.LLM_PROVIDER == "gemini" else _call_anthropic
        text, it, ot = call(system, user, max_tokens)
        cost = it / 1e6 * config.LLM_PRICE_IN + ot / 1e6 * config.LLM_PRICE_OUT
        now = dt.datetime.now(dt.timezone.utc)
        db.x("INSERT INTO llm_costs(ts,day,purpose,in_tok,out_tok,cost) VALUES(?,?,?,?,?,?)",
             (db.utcnow(), now.strftime("%Y-%m-%d"), purpose, it, ot, cost))
        return extract_json(text)
    except Exception as e:  # network, auth, quota...
        db.log_run("llm_error", "%s failed: %s" % (purpose, e))
        return None
