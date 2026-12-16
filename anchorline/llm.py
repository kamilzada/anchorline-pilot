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


_models_cache: list = []


def _gemini_models() -> list:
    """Configured model first, then whatever flash models this key can actually use (newest first)."""
    import requests
    if not _models_cache:
        found = []
        try:
            r = requests.get("https://generativelanguage.googleapis.com/v1beta/models?pageSize=200",
                             headers={"x-goog-api-key": config.GEMINI_API_KEY}, timeout=30)
            for m in r.json().get("models", []):
                n = m["name"].split("/")[-1]
                if "generateContent" in m.get("supportedGenerationMethods", []) and "flash" in n and \
                        not any(x in n for x in ("lite", "image", "tts", "live", "audio", "robotics", "exp", "thinking", "8b")):
                    found.append(n)
        except Exception:
            pass

        def ver(n):
            nums = re.findall(r"\d+(?:\.\d+)?", n)
            return (float(nums[0]) if nums else 0, "preview" not in n)
        found.sort(key=ver, reverse=True)
        _models_cache.extend(found)
    out, seen = [], set()
    for n in [config.LLM_MODEL] + _models_cache + ["gemini-flash-latest"]:
        if n not in seen:
            seen.add(n)
            out.append(n)
    return out[:6]


def _call_gemini(system: str, user: str, max_tokens: int):
    import requests
    import time
    last_err = "no model tried"
    for m in _gemini_models():
        for attempt in range(3):
            try:
                r = requests.post(
                    "https://generativelanguage.googleapis.com/v1beta/models/%s:generateContent" % m,
                    headers={"x-goog-api-key": config.GEMINI_API_KEY, "Content-Type": "application/json"},
                    json={"systemInstruction": {"parts": [{"text": system}]},
                          "contents": [{"role": "user", "parts": [{"text": user}]}],
                          "generationConfig": {"maxOutputTokens": max_tokens * 4, "temperature": 0.2,
                                               "responseMimeType": "application/json"}},
                    timeout=45)
            except requests.RequestException as ex:  # timeout / connection: retry, then next model
                last_err = "%s -> %s" % (m, str(ex)[:120])
                time.sleep(3)
                continue
            if r.status_code == 200:
                d = r.json()
                text = "".join(p.get("text", "") for p in d["candidates"][0]["content"]["parts"])
                u = d.get("usageMetadata", {})
                if m != config.LLM_MODEL:
                    config.LLM_MODEL = m  # remember what works
                return text, u.get("promptTokenCount", 0), u.get("candidatesTokenCount", 0)
            last_err = "%s -> %s %s" % (m, r.status_code, r.text[:160].replace("\n", " "))
            if r.status_code in (429, 500, 503):
                time.sleep(4 * (attempt + 1))  # busy: retry same model
                continue
            break  # 400/403/404: try the next model
    raise RuntimeError("Gemini unavailable: " + last_err)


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
