"""Deribit volatility index (DVOL) adapter - public REST, no API key.

Phase 1f: pulls the latest 1-minute DVOL close for BTC or ETH.

Schema returned by `snapshot(symbol)`:
  {"dvol": float, "ts_ms": int}
"""
from __future__ import annotations

import json
import time
import urllib.request

API = "https://www.deribit.com/api/v2"
_TIMEOUT = 10
_WINDOW_MS = 600_000  # 10 min window: tolerant of Deribit lag


def snapshot(symbol: str) -> dict:
    """Return latest DVOL close for `symbol` ('BTC' or 'ETH')."""
    ccy = symbol.upper()
    if ccy not in ("BTC", "ETH"):
        raise ValueError(f"deribit_iv: unsupported symbol {symbol!r}")
    now_ms = int(time.time() * 1000)
    url = (
        f"{API}/public/get_volatility_index_data"
        f"?currency={ccy}"
        f"&start_timestamp={now_ms - _WINDOW_MS}"
        f"&end_timestamp={now_ms}"
        f"&resolution=60"
    )
    with urllib.request.urlopen(url, timeout=_TIMEOUT) as resp:
        payload = json.loads(resp.read().decode())
    rows = payload.get("result", {}).get("data") or []
    if not rows:
        raise RuntimeError("deribit_iv: empty data window")
    last = rows[-1]
    # Row shape per Deribit docs: [ts_ms, open, high, low, close]
    return {"dvol": float(last[4]), "ts_ms": int(last[0])}
