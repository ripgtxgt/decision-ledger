"""Phase 2 on-chain adapter.

Pulls cheap public signals (DefiLlama stablecoin supply, Etherscan gas)
and optional Nansen / Arkham endpoints if their API keys are present in
env. Designed to degrade gracefully — every sub-call lives in its own try
block and writes a per-source error string, never raises through.

Env overrides (all optional):
  ONCHAIN_DEFILLAMA_BASE   default: https://stablecoins.llama.fi
  ONCHAIN_ETHERSCAN_BASE   default: https://api.etherscan.io
  ETHERSCAN_API_KEY        free key, raises rate limit
  NANSEN_API_KEY           if set, queries Nansen smart-money endpoint
  NANSEN_BASE              default: https://api.nansen.ai
  ARKHAM_API_KEY           if set, queries Arkham public-data endpoint
  ARKHAM_BASE              default: https://api.arkhamintelligence.com

Returned shape (None for any missing piece):
  {
    "stablecoin_supply": {"USDT": float, "USDC": float, "delta_24h": float},
    "eth_gas_gwei": {"safe": float, "propose": float, "fast": float},
    "nansen_smart_money": {...} | None,
    "arkham_flow": {...} | None,
    "source": "phase2-defillama+etherscan",
    "errors": {label: "ExcType: msg"},
  }
"""
from __future__ import annotations

import json
import os
import urllib.parse
import urllib.request

_TIMEOUT = 10
_UA = "Mozilla/5.0 (decision-ledger/0.2; +https://example.local)"

_DEFILLAMA_BASE = os.environ.get(
    "ONCHAIN_DEFILLAMA_BASE", "https://stablecoins.llama.fi")
_ETHERSCAN_BASE = os.environ.get(
    "ONCHAIN_ETHERSCAN_BASE", "https://api.etherscan.io")
_NANSEN_BASE = os.environ.get("NANSEN_BASE", "https://api.nansen.ai")
_ARKHAM_BASE = os.environ.get("ARKHAM_BASE", "https://api.arkhamintelligence.com")


def _http_json(url: str, headers: dict | None = None) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": _UA, **(headers or {})})
    with urllib.request.urlopen(req, timeout=_TIMEOUT) as resp:
        return json.loads(resp.read().decode())


def _stablecoin_supply() -> dict:
    """Total circulating supply for top stables + 24h delta.

    DefiLlama public endpoint, no key required. We pull `/stablecoins?
    includePrices=false` then aggregate the two majors (USDT, USDC).
    """
    payload = _http_json(_DEFILLAMA_BASE + "/stablecoins?includePrices=false")
    out = {}
    for entry in payload.get("peggedAssets", []):
        sym = entry.get("symbol")
        if sym not in ("USDT", "USDC"):
            continue
        circ = entry.get("circulating") or {}
        circ_prev = entry.get("circulatingPrevDay") or {}
        cur = float(circ.get("peggedUSD") or 0)
        prev = float(circ_prev.get("peggedUSD") or 0)
        out[sym] = {
            "supply_usd": cur,
            "delta_24h_usd": cur - prev,
            "delta_24h_pct": ((cur - prev) / prev * 100.0) if prev else None,
        }
    total_delta = sum(v["delta_24h_usd"] for v in out.values())
    out["delta_24h_total_usd"] = total_delta
    return out


def _eth_gas() -> dict:
    """Etherscan gastracker — free, optional API key for higher rate limit."""
    key = os.environ.get("ETHERSCAN_API_KEY")
    params = {"module": "gastracker", "action": "gasoracle"}
    if key:
        params["apikey"] = key
    url = _ETHERSCAN_BASE + "/api?" + urllib.parse.urlencode(params)
    payload = _http_json(url)
    result = payload.get("result") or {}
    if not isinstance(result, dict):
        raise RuntimeError(str(result))
    return {
        "safe": float(result.get("SafeGasPrice") or 0),
        "propose": float(result.get("ProposeGasPrice") or 0),
        "fast": float(result.get("FastGasPrice") or 0),
    }


def _nansen_smart_money(symbol: str) -> dict | None:
    """Nansen smart-money summary. Skips silently if no key configured."""
    key = os.environ.get("NANSEN_API_KEY")
    if not key:
        return None
    chain = "ethereum"
    asset = {"BTC": "WBTC", "ETH": "ETH"}.get(symbol, symbol)
    url = (
        _NANSEN_BASE
        + f"/api/v1/smart-money/{chain}/holdings?asset={asset}"
    )
    return _http_json(url, headers={"Authorization": "Bearer " + key})


def _arkham_flow(symbol: str) -> dict | None:
    """Arkham public-data flow snapshot. Skips silently if no key configured."""
    key = os.environ.get("ARKHAM_API_KEY")
    if not key:
        return None
    asset = {"BTC": "bitcoin", "ETH": "ethereum"}.get(symbol, symbol.lower())
    url = _ARKHAM_BASE + f"/intelligence/asset/{asset}/flows?window=24h"
    return _http_json(url, headers={"X-API-Key": key})


def snapshot(symbol: str) -> dict:
    errors: dict[str, str] = {}

    def _safe(label, fn):
        try:
            return fn()
        except Exception as e:  # noqa: BLE001
            errors[label] = f"{type(e).__name__}: {e}"
            return None

    stables = _safe("stablecoin_supply", _stablecoin_supply)
    gas = _safe("eth_gas", _eth_gas)
    nansen = _safe("nansen_smart_money", lambda: _nansen_smart_money(symbol))
    arkham = _safe("arkham_flow", lambda: _arkham_flow(symbol))

    return {
        "stablecoin_supply": stables,
        "eth_gas_gwei": gas,
        "nansen_smart_money": nansen,
        "arkham_flow": arkham,
        "source": "phase2-defillama+etherscan"
                  + ("+nansen" if nansen else "")
                  + ("+arkham" if arkham else ""),
        "errors": errors,
    }
