"""Pilot rules: defaults, a validated patch mechanism, and pure risk maths.

The LLM never touches these directly. Email changes are parsed into a patch that
is checked and clamped here, and every order goes through `buy_qty`.
"""
from __future__ import annotations

import json
import math
from typing import Any, Dict, List, Tuple

from . import db

DEFAULTS: Dict[str, Any] = {
    "max_position_pct": 10.0,   # brief: no single stock above 10% of portfolio
    "max_hold_days": 3,         # brief: sold within three trading days (entry day counts as day 1)
    "trade_size_pct": 3.5,      # target size of one new position
    "min_cash_pct": 10.0,       # cash reserve: account must never run out of cash
    "max_trades_per_day": 10,
    "min_confidence": 0.6,
    "take_profit_pct": 2.0,
    "stop_loss_pct": 1.5,
    "paused": False,
    "liquidate_all": False,    # one-shot: sell every open position at the next market-open check
    "blocked_tickers": [],
    "only_tickers": [],
    "extra_instructions": [],   # free-text standing orders from Karthik, shown to the trading LLM
}

# key -> (kind, low, high)
LIMITS = {
    "max_position_pct": ("float", 1, 100),
    "max_hold_days": ("int", 1, 10),
    "trade_size_pct": ("float", 0.5, 100),
    "min_cash_pct": ("float", 0, 95),
    "max_trades_per_day": ("int", 0, 50),
    "min_confidence": ("float", 0, 1),
    "take_profit_pct": ("float", 0.5, 50),
    "stop_loss_pct": ("float", 0.5, 50),
}


def get() -> Dict[str, Any]:
    stored = db.kv_get("rules", {}) or {}
    r = dict(DEFAULTS)
    r.update(stored)
    return r


def save(r: Dict[str, Any]) -> None:
    db.kv_set("rules", r)


def _tickers(v: Any) -> List[str]:
    if isinstance(v, str):
        v = [p for p in v.replace(",", " ").split() if p]
    return sorted({str(t).upper().strip() for t in (v or []) if str(t).strip()})


def apply_patch(current: Dict[str, Any], patch: Dict[str, Any]) -> Tuple[Dict[str, Any], List[str], List[str]]:
    """Validate a patch. Returns (new_rules, applied_notes, rejected_notes)."""
    new = dict(current)
    new["extra_instructions"] = list(current.get("extra_instructions", []))
    applied: List[str] = []
    rejected: List[str] = []
    for key, val in (patch or {}).items():
        try:
            if key in LIMITS:
                kind, lo, hi = LIMITS[key]
                num = int(float(val)) if kind == "int" else float(val)
                if num < lo or num > hi:
                    rejected.append("%s=%s outside allowed range %s-%s" % (key, val, lo, hi))
                    continue
                if new.get(key) != num:
                    applied.append("%s: %s -> %s" % (key, new.get(key), num))
                new[key] = num
            elif key == "liquidate_all":
                b = val if isinstance(val, bool) else str(val).lower() in ("true", "yes", "1")
                new["liquidate_all"] = b
                if b:
                    applied.append("liquidate_all: all open positions will be sold at the next market-open check")
            elif key == "paused":
                b = val if isinstance(val, bool) else str(val).lower() in ("true", "yes", "1")
                applied.append("paused: %s -> %s" % (new.get("paused"), b))
                new["paused"] = b
            elif key in ("blocked_tickers", "only_tickers"):
                t = _tickers(val)
                applied.append("%s: %s -> %s" % (key, new.get(key) or "none", t or "none"))
                new[key] = t
            elif key == "add_instructions":
                for s in ([val] if isinstance(val, str) else list(val or [])):
                    s = str(s).strip()
                    if s and s not in new["extra_instructions"]:
                        new["extra_instructions"].append(s)
                        applied.append("standing instruction added: " + s)
            elif key == "clear_instructions" and val:
                new["extra_instructions"] = []
                applied.append("standing instructions cleared")
            else:
                rejected.append("unknown setting '%s'" % key)
        except (TypeError, ValueError):
            rejected.append("%s=%r is not a valid value" % (key, val))
    return new, applied, rejected


def held_days_limit_hit(held_days: int, rules: Dict[str, Any]) -> bool:
    return held_days >= int(rules["max_hold_days"])


def buy_qty(price: float, equity: float, cash: float, pending_buy_value: float,
            rules: Dict[str, Any]) -> Tuple[int, str]:
    """Whole shares we may buy for a NEW position, or (0, reason).

    Enforces: position <= max_position_pct of equity (2% safety buffer for price drift),
    cash after the buy >= min_cash_pct reserve (and never negative), size target.
    """
    if price <= 0 or equity <= 0:
        return 0, "no valid price/equity"
    px = price * 1.01  # market orders can fill slightly higher
    size_pct = min(rules["trade_size_pct"], rules["max_position_pct"])
    target = equity * size_pct / 100.0
    cap_room = equity * rules["max_position_pct"] / 100.0 * 0.98
    reserve = equity * rules["min_cash_pct"] / 100.0
    cash_room = cash - pending_buy_value - reserve
    budget = min(target, cap_room, cash_room)
    if budget < px:
        if cash_room < px:
            return 0, "not enough cash above the %.0f%% reserve" % rules["min_cash_pct"]
        return 0, "one share exceeds the position budget"
    return int(math.floor(budget / px)), ""


def reliability(wins: int, losses: int) -> float:
    """Laplace-smoothed win rate of trades a news source triggered."""
    return (wins + 1.0) / (wins + losses + 2.0)
