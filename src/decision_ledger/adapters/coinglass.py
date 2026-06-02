"""Coinglass v4 futures API adapter — historical OHLC, funding, OI, L/S ratio.

Authenticated via `CG-API-KEY` header (Coinglass Startup plan, 80 req/min).
This is the FIRST controlled exception to the 'public endpoints + no API key'
rule — used primarily for backfill so backtest.py has real history (180 days
of 4h bars) instead of a thin live-only replay log.

Env vars (loaded lazily via _secrets):
  COINGLASS_API_KEY  - required, from secrets/decision-ledger.env
  COINGLASS_API_BASE - optional override, default open-api-v4.coinglass.com
  COINGLASS_EXCHANGE - optional override, default Binance

v4 endpoint reference: https://docs.coinglass.com/  (subject to drift; if a
path 404s, check the docs and update the four constants below.)
"""
from __future__ import annotations

import json
import os
import urllib.parse
import urllib.request

from .. import _secrets

_API = os.environ.get("COINGLASS_API_BASE",
                      "https://open-api-v4.coinglass.com").rstrip("/")
_EX = os.environ.get("COINGLASS_EXCHANGE", "Binance")
_TIMEOUT = 15

# Path constants — verified live against open-api-v4.coinglass.com 2026-05-19.
# Coinglass v4 does NOT expose raw futures-price OHLC under this base; klines
# come from Binance fapi (free, public) — see binance_fapi.klines().
# The three derivatives-metrics paths below all return HTTP 200 with body
# code=0 once the account plan covers them. Pre-plan they return code=401
# "Upgrade plan" with HTTP 200.
_PATH_KLINE = None  # intentionally unset; use binance_fapi.klines instead
_PATH_FUNDING = "/api/futures/funding-rate/history"
_PATH_OI = "/api/futures/open-interest/history"
_PATH_LSR = "/api/futures/global-long-short-account-ratio/history"


def _key() -> str:
    return _secrets.require("COINGLASS_API_KEY")


def _get(path: str, params: dict) -> dict:
    qs = urllib.parse.urlencode(
        {k: v for k, v in params.items() if v is not None}
    )
    url = f"{_API}{path}?{qs}"
    req = urllib.request.Request(
        url,
        headers={
            "CG-API-KEY": _key(),
            "accept": "application/json",
        },
    )
    with urllib.request.urlopen(req, timeout=_TIMEOUT) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    code = str(payload.get("code", ""))
    if code and code not in ("0", "200"):
        raise RuntimeError(
            f"coinglass {path} code={code!r} msg={payload.get('msg')!r}"
        )
    return payload


def _history(path: str, symbol: str, interval: str, limit: int,
             end_time_ms):
    payload = _get(path, {
        "exchange": _EX,
        "symbol": symbol,
        "interval": interval,
        "limit": limit,
        "endTime": end_time_ms,
    })
    rows = payload.get("data") or []
    if rows and rows[0].get("t") is not None and rows[-1].get("t") is not None:
        if rows[0]["t"] > rows[-1]["t"]:
            rows = list(reversed(rows))
    return rows


def kline_history(symbol, interval="4h", limit=1000, end_time_ms=None):
    """Coinglass v4 does not expose futures OHLC under open-api-v4.

    Callers should use `decision_ledger.adapters.binance_fapi.klines()` for
    historical OHLC (free, public, exchange-native source).
    """
    raise NotImplementedError(
        "Coinglass v4 has no futures-OHLC endpoint; use binance_fapi.klines"
    )


def funding_history(symbol, interval="4h", limit=1000, end_time_ms=None):
    """Funding-rate OHLC per bar; `c` is the close-of-bar funding rate."""
    return _history(_PATH_FUNDING, symbol, interval, limit, end_time_ms)


def open_interest_history(symbol, interval="4h", limit=1000, end_time_ms=None):
    """Open-interest OHLC; `c` is close-of-bar OI (USD)."""
    return _history(_PATH_OI, symbol, interval, limit, end_time_ms)


def long_short_ratio_history(symbol, interval="4h", limit=1000,
                             end_time_ms=None):
    """Global long/short account ratio per bar; `c` is close-of-bar ratio."""
    return _history(_PATH_LSR, symbol, interval, limit, end_time_ms)
