"""Binance USDT-M fapi adapter (fapi.binance.com) - public, no API key required.

Endpoints used:
  /fapi/v1/klines
  /fapi/v1/depth
  /fapi/v1/fundingRate
  /fapi/v1/openInterest
  /futures/data/openInterestHist           (1h % change)
  /futures/data/topLongShortAccountRatio   (Phase-1 smart-money proxy)
  /futures/data/takerlongshortRatio        (Phase-1 smart-money proxy)

Returned features:
  price, rsi, adx, vol_ratio, ob_imbalance,
  funding, oi_change_1h, long_short_ratio, taker_buy_sell.
"""
from __future__ import annotations

import json
import os
import urllib.parse
import urllib.request

from . import _indicators as ind

API = os.environ.get("BINANCE_FAPI_BASE", "https://fapi.binance.com").rstrip("/")
_TIMEOUT = 10


def _get(path: str, params: dict) -> object:
    qs = urllib.parse.urlencode(params)
    url = f"{API}{path}?{qs}"
    with urllib.request.urlopen(url, timeout=_TIMEOUT) as resp:
        return json.loads(resp.read().decode())


def klines(symbol, interval="1h", limit=50):
    return _get("/fapi/v1/klines",
                {"symbol": symbol, "interval": interval, "limit": limit})


def depth(symbol, limit=20):
    return _get("/fapi/v1/depth", {"symbol": symbol, "limit": limit})


def funding_rate(symbol):
    arr = _get("/fapi/v1/fundingRate", {"symbol": symbol, "limit": 1})
    return float(arr[0]["fundingRate"]) if arr else None


def open_interest_change_1h(symbol):
    arr = _get("/futures/data/openInterestHist",
               {"symbol": symbol, "period": "1h", "limit": 2})
    if len(arr) < 2:
        return None
    prev = float(arr[0]["sumOpenInterest"])
    cur = float(arr[1]["sumOpenInterest"])
    return (cur - prev) / prev if prev else None


def long_short_ratio(symbol):
    arr = _get("/futures/data/topLongShortAccountRatio",
               {"symbol": symbol, "period": "1h", "limit": 1})
    return float(arr[0]["longShortRatio"]) if arr else None


def taker_buy_sell(symbol):
    arr = _get("/futures/data/takerlongshortRatio",
               {"symbol": symbol, "period": "1h", "limit": 1})
    return float(arr[0]["buySellRatio"]) if arr else None


def snapshot(symbol: str) -> dict:
    """Return perp features for `symbol` (e.g. BTCUSDT)."""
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
        "funding": funding_rate(symbol),
        "oi_change_1h": open_interest_change_1h(symbol),
        "long_short_ratio": long_short_ratio(symbol),
        "taker_buy_sell": taker_buy_sell(symbol),
    }
