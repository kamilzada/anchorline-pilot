"""Thin Alpaca REST client. Refuses to talk to anything but the paper API."""
from __future__ import annotations

import time
from typing import Any, Dict, List, Optional

import requests

from . import config


class BrokerError(Exception):
    pass


class Alpaca:
    def __init__(self, key: str = "", secret: str = "", base: str = "", data: str = ""):
        self.base = (base or config.ALPACA_BASE).rstrip("/")
        self.data = (data or config.ALPACA_DATA).rstrip("/")
        if "paper-api.alpaca.markets" not in self.base:
            raise BrokerError("Refusing to start: ALPACA_BASE must be the PAPER api (paper-api.alpaca.markets).")
        self.s = requests.Session()
        self.s.headers.update({
            "APCA-API-KEY-ID": key or config.ALPACA_KEY,
            "APCA-API-SECRET-KEY": secret or config.ALPACA_SECRET,
        })

    def _req(self, method: str, url: str, **kw: Any) -> Any:
        last = None
        for attempt in range(3):
            try:
                r = self.s.request(method, url, timeout=20, **kw)
                if r.status_code == 429 or r.status_code >= 500:
                    last = BrokerError("%s %s -> %s" % (method, url, r.status_code))
                    time.sleep(1.5 * (attempt + 1))
                    continue
                if r.status_code >= 400:
                    raise BrokerError("%s %s -> %s %s" % (method, url, r.status_code, r.text[:300]))
                return r.json() if r.text else {}
            except requests.RequestException as e:
                last = BrokerError(str(e))
                time.sleep(1.5 * (attempt + 1))
        raise last or BrokerError("request failed")

    # --- account ---
    def account(self) -> Dict[str, Any]:
        return self._req("GET", self.base + "/v2/account")

    def positions(self) -> List[Dict[str, Any]]:
        return self._req("GET", self.base + "/v2/positions")

    def clock(self) -> Dict[str, Any]:
        return self._req("GET", self.base + "/v2/clock")

    def calendar(self, start: str, end: str) -> List[Dict[str, Any]]:
        return self._req("GET", self.base + "/v2/calendar", params={"start": start, "end": end})

    def asset(self, symbol: str) -> Optional[Dict[str, Any]]:
        try:
            return self._req("GET", self.base + "/v2/assets/" + symbol)
        except BrokerError:
            return None

    # --- orders ---
    def submit_market(self, symbol: str, qty: int, side: str, client_id: str) -> Dict[str, Any]:
        body = {"symbol": symbol, "qty": str(int(qty)), "side": side, "type": "market",
                "time_in_force": "day", "client_order_id": client_id}
        return self._req("POST", self.base + "/v2/orders", json=body)

    def get_order(self, order_id: str) -> Dict[str, Any]:
        return self._req("GET", self.base + "/v2/orders/" + order_id)

    def list_orders(self, status: str = "all", limit: int = 200) -> List[Dict[str, Any]]:
        return self._req("GET", self.base + "/v2/orders", params={"status": status, "limit": limit, "direction": "desc"})

    # --- prices ---
    def snapshots(self, symbols: List[str]) -> Dict[str, Any]:
        return self._req("GET", self.data + "/v2/stocks/snapshots", params={"symbols": ",".join(symbols), "feed": "iex"})

    def last_price(self, symbol: str) -> float:
        d = self._req("GET", self.data + "/v2/stocks/%s/trades/latest" % symbol, params={"feed": "iex"})
        return float(d["trade"]["p"])
