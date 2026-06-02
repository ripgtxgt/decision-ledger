"""Compose a full decision-time snapshot per the 1/2/3/4 spec.

Schema:
  {
    "ts": ISO8601 UTC, "symbol": "BTC"|"ETH",
    "spot": {price, rsi, adx, vol_ratio, ob_imbalance},
    "fapi": {price, rsi, adx, vol_ratio, ob_imbalance,
             funding, oi_change_1h, long_short_ratio, taker_buy_sell},
    "basis": spot.price - fapi.price,
    "fear_greed": {value, classification, ts},
    "bviv": {dvol, ts_ms} | None,                          # deribit_iv
    "polymarket_signal": {top_markets: [...]} | None,
    "macro_phase": {phase, next_event} | None,             # macro_calendar
    "smart_money": {long_short_ratio, taker_buy_sell, source},
    "errors": {adapter_label: 'ExcType: msg', ...},
  }

Design rule: unimplemented or failing adapters degrade gracefully to None
+ an entry in `errors`; a single bad feed never crashes the snapshot.
"""
from __future__ import annotations

from datetime import datetime, timezone

from ..adapters import (
    binance_spot, binance_fapi, fear_greed, smart_money,
    deribit_iv, polymarket, macro_calendar, onchain,
)

_SYMBOL_MAP = {
    "BTC": "BTCUSDT",
    "ETH": "ETHUSDT",
}


def _safe(label: str, fn, errors: dict):
    try:
        return fn()
    except Exception as e:  # noqa: BLE001 - feed-level isolation is intentional
        errors[label] = f"{type(e).__name__}: {e}"
        return None


def _now_iso() -> str:
    return (datetime.now(timezone.utc)
            .isoformat(timespec="seconds")
            .replace("+00:00", "Z"))


def build(symbol: str) -> dict:
    """Compose snapshot from all adapters for symbol ('BTC' | 'ETH')."""
    if symbol not in _SYMBOL_MAP:
        raise ValueError(f"Phase 1 only supports BTC / ETH, got {symbol!r}")
    pair = _SYMBOL_MAP[symbol]
    errors = {}

    spot = _safe("binance_spot", lambda: binance_spot.snapshot(pair), errors)
    fapi = _safe("binance_fapi", lambda: binance_fapi.snapshot(pair), errors)
    fg = _safe("fear_greed", fear_greed.snapshot, errors)
    sm = _safe("smart_money", lambda: smart_money.snapshot(pair), errors)
    dvol = _safe("deribit_iv", lambda: deribit_iv.snapshot(symbol), errors)
    poly = _safe("polymarket", lambda: polymarket.snapshot(symbol), errors)
    now_iso = _now_iso()
    macro = _safe("macro_calendar",
                  lambda: macro_calendar.snapshot(now_iso), errors)

    basis = None
    if spot and fapi and spot.get("price") and fapi.get("price"):
        basis = spot["price"] - fapi["price"]

    return {
        "ts": now_iso,
        "symbol": symbol,
        "spot": spot,
        "fapi": fapi,
        "basis": basis,
        "fear_greed": fg,
        "bviv": dvol,
        "polymarket_signal": poly,
        "macro_phase": macro,
        "smart_money": sm,
        "errors": errors,
    }
