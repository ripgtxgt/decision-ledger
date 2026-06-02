#!/usr/bin/env python3
"""Probe Coinglass v4 endpoint candidates and report HTTP/body code per path.

Usage:
    export COINGLASS_API_KEY=...        # or `set -a; . secrets/...env; set +a`
    python3 scripts/cg_probe.py

Prints one line per candidate:
    [STATUS] code=<json-code> msg=<json-msg | http-error> PATH=<path>

A `code=0` (or numeric 200) means the path is alive and the plan covers it.
`code=401 msg='Upgrade plan'` means path exists but plan-locked.
HTTP 404 means the path is wrong (rename/typo).
"""
from __future__ import annotations

import json
import os
import pathlib
import sys
import urllib.error
import urllib.parse
import urllib.request

_HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(_HERE.parent / "src"))
try:
    from decision_ledger import _secrets  # type: ignore
    _secrets.load()
except Exception:
    # fallback: parse the env file directly
    _env_path = _HERE.parent / "secrets" / "decision-ledger.env"
    if _env_path.is_file():
        for _line in _env_path.read_text().splitlines():
            _line = _line.strip()
            if not _line or _line.startswith("#") or "=" not in _line:
                continue
            _k, _, _v = _line.partition("=")
            os.environ.setdefault(_k.strip(),
                                  _v.strip().strip('"').strip("'"))

API = os.environ.get(
    "COINGLASS_API_BASE", "https://open-api-v4.coinglass.com"
).rstrip("/")
KEY = os.environ.get("COINGLASS_API_KEY")
EX = os.environ.get("COINGLASS_EXCHANGE", "Binance")
SYMBOL = "BTCUSDT"
INTERVAL = "4h"

if not KEY:
    sys.stderr.write("ERROR: COINGLASS_API_KEY not set\n")
    sys.exit(2)

# Each entry: (label, path, extra_query)
_KQ = {"exchange": EX, "symbol": SYMBOL, "interval": INTERVAL, "limit": 2}
CANDIDATES = [
    # ── wider kline / ohlc sweep ───────────────────────────────────────
    ("kline.A", "/api/futures/price/ohlc-history", _KQ),
    ("kline.B", "/api/futures/kline/history", _KQ),
    ("kline.C", "/api/futures/ohlc-history", _KQ),
    ("kline.D", "/api/futures/price-history", _KQ),
    ("kline.E", "/api/futures/price-ohlc-history", _KQ),
    ("kline.F", "/api/futures/pair/markets", {"symbol": SYMBOL}),
    ("kline.G", "/api/futures/coins-price-change", {}),
    ("kline.H", "/api/futures/kline-history", _KQ),
    ("kline.I", "/api/futures/ohlc/history", _KQ),
    ("kline.J", "/api/futures/price-ohlc/history", _KQ),
    ("kline.K", "/api/futures/markets-history", _KQ),
    ("kline.L", "/api/futures/pairs-markets", {"symbol": SYMBOL}),
    ("kline.M", "/api/futures/price/kline-history", _KQ),
    ("kline.N", "/api/index/futures/ohlc-history", _KQ),
    ("kline.O", "/api/index/futures-price/ohlc-history", _KQ),
    ("kline.P", "/api/futures/aggregated-ohlc-history", _KQ),
    ("kline.Q", "/api/futures/aggregated-coin-ohlc-history",
     {"symbol": "BTC", "interval": INTERVAL, "limit": 2}),
    ("kline.R", "/api/futures/aggregated-pair-ohlc-history",
     {"symbol": SYMBOL, "interval": INTERVAL, "limit": 2}),
    ("kline.S", "/api/futures/price/aggregated-history", _KQ),
    ("kline.T", "/api/spot/price/ohlc-history", _KQ),
    ("kline.U", "/api/spot/price/history", _KQ),
    ("kline.V", "/api/futures/price-aggregated-history", _KQ),
    ("kline.W", "/api/futures/index-price/ohlc-history", _KQ),
    ("kline.X", "/api/index-price/ohlc-history", _KQ),
    ("kline.Y", "/api/futures/coins-price-ohlc-history",
     {"symbol": "BTC", "interval": INTERVAL, "limit": 2}),
    ("kline.Z", "/api/futures/exchange-info", {}),
    # account tier probe
    ("acct.A", "/api/account/info", {}),
    ("acct.B", "/api/user/info", {}),
    ("acct.C", "/api/api-key/info", {}),
    ("acct.D", "/api/me", {}),
    ("acct.E", "/api/account", {}),
    ("acct.F", "/api/v4/account/info", {}),
    # any free / minimal coverage we missed
    ("free.A", "/api/futures/coins-markets",
     {"exchange": EX, "symbol": "BTC"}),
    ("free.B", "/api/spot/coins-markets", {"symbol": "BTC"}),
    ("free.C", "/api/info", {}),
    ("free.D", "/api/free-historical-data/exchange-list", {}),
    # funding rate
    ("fund.A", "/api/futures/funding-rate/ohlc-history",
     {"exchange": EX, "symbol": SYMBOL, "interval": INTERVAL, "limit": 2}),
    ("fund.B", "/api/futures/funding-rate/history",
     {"exchange": EX, "symbol": SYMBOL, "interval": INTERVAL, "limit": 2}),
    ("fund.C", "/api/futures/fundingRate/ohlc-history",
     {"exchange": EX, "symbol": SYMBOL, "interval": INTERVAL, "limit": 2}),
    ("fund.D", "/api/futures/funding-rate-history",
     {"exchange": EX, "symbol": SYMBOL, "interval": INTERVAL, "limit": 2}),
    ("fund.E", "/api/futures/funding-rate/exchange-list",
     {"symbol": SYMBOL}),
    # open interest
    ("oi.A", "/api/futures/open-interest/ohlc-history",
     {"exchange": EX, "symbol": SYMBOL, "interval": INTERVAL, "limit": 2}),
    ("oi.B", "/api/futures/open-interest/history",
     {"exchange": EX, "symbol": SYMBOL, "interval": INTERVAL, "limit": 2}),
    ("oi.C", "/api/futures/openInterest/ohlc-history",
     {"exchange": EX, "symbol": SYMBOL, "interval": INTERVAL, "limit": 2}),
    ("oi.D", "/api/futures/open-interest-history",
     {"exchange": EX, "symbol": SYMBOL, "interval": INTERVAL, "limit": 2}),
    ("oi.E", "/api/futures/open-interest/exchange-list",
     {"symbol": SYMBOL}),
    # long/short ratio
    ("lsr.A", "/api/futures/global-long-short-account-ratio/history",
     {"exchange": EX, "symbol": SYMBOL, "interval": INTERVAL, "limit": 2}),
    ("lsr.B", "/api/futures/global-long-short-account-ratio",
     {"exchange": EX, "symbol": SYMBOL, "interval": INTERVAL, "limit": 2}),
    ("lsr.C", "/api/futures/long-short-ratio/history",
     {"exchange": EX, "symbol": SYMBOL, "interval": INTERVAL, "limit": 2}),
    ("lsr.D", "/api/futures/top-long-short-account-ratio/history",
     {"exchange": EX, "symbol": SYMBOL, "interval": INTERVAL, "limit": 2}),
    ("lsr.E", "/api/futures/top-long-short-position-ratio/history",
     {"exchange": EX, "symbol": SYMBOL, "interval": INTERVAL, "limit": 2}),
    # known-good sanity check (returned 401 last time → path exists)
    ("sanity.coins-markets", "/api/futures/coins-markets", {}),
    ("sanity.supported-coins", "/api/futures/supported-coins", {}),
    ("sanity.supported-exchange-pairs",
     "/api/futures/supported-exchange-pairs", {}),
]


def probe(path: str, params: dict) -> tuple[str, str, str]:
    qs = urllib.parse.urlencode(params)
    url = f"{API}{path}" + (f"?{qs}" if qs else "")
    req = urllib.request.Request(
        url,
        headers={"CG-API-KEY": KEY, "accept": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=12) as resp:
            body = resp.read().decode("utf-8", errors="replace")
            http = str(resp.status)
    except urllib.error.HTTPError as e:
        http = f"HTTP{e.code}"
        try:
            body = e.read().decode("utf-8", errors="replace")
        except Exception:
            body = ""
    except Exception as e:
        return ("ERR", "-", repr(e))
    try:
        j = json.loads(body)
        code = str(j.get("code", ""))
        msg = str(j.get("msg", j.get("message", "")))
    except Exception:
        code = "-"
        msg = body[:120].replace("\n", " ")
    return (http, code, msg)


def main() -> int:
    rows = []
    for label, path, params in CANDIDATES:
        http, code, msg = probe(path, params)
        rows.append((label, http, code, msg, path))
    width_label = max(len(r[0]) for r in rows)
    print(f"=== Coinglass v4 probe — base={API} exchange={EX} sym={SYMBOL} ===")
    for label, http, code, msg, path in rows:
        if len(msg) > 60:
            msg = msg[:57] + "..."
        print(f"[{http:>7}] code={code:>4} {label:<{width_label}}  {path}")
        if msg:
            print(f"            └─ msg={msg}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
