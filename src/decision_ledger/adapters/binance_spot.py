"""Binance spot adapter (api.binance.com) - public, no API key required.

Features returned by `snapshot(symbol)`:
  price, rsi(14, 1h), adx(14, 1h), vol_ratio(24h base), ob_imbalance(top-20).
"""
from __future__ import annotations

import json
import os
import urllib.parse
import urllib.request

from . import _indicators as ind

API = os.environ.get("BINANCE_SPOT_BASE", "https://api.binance.com").rstrip("/")
_TIMEOUT = 10


def _get(path: str, params: dict) -> object:
    qs = urllib.parse.urlencode(params)
    url = f"{API}{path}?{qs}"
    with urllib.request.urlopen(url, timeout=_TIMEOUT) as resp:
        return json.loads(resp.read().decode())


def klines(symbol: str, interval: str = "1h", limit: int = 50) -> list:
    return _get("/api/v3/klines",
                {"symbol": symbol, "interval": interval, "limit": limit})


def depth(symbol: str, limit: int = 20) -> dict:
    return _get("/api/v3/depth", {"symbol": symbol, "limit": limit})


def snapshot(symbol: str) -> dict:
    """Return spot features for `symbol` (e.g. BTCUSDT)."""
    k = klines(symbol, "1h", 50)
    closes = [float(c[4]) for c in k]
    highs = [float(c[2]) for c in k]
    lows = [float(c[3]) for c in k]
    vols = [float(c[5]) for c in k]
    d = depth(symbol, 20)
    return {
        "price": closes[-1],
        "rsi": ind.rsi(closes, 14),
        "adx": ind.adx(highs, lows, closes, 14),
        "vol_ratio": ind.vol_ratio(vols, 24),
        "ob_imbalance": ind.ob_imbalance(d["bids"], d["asks"]),
    }
