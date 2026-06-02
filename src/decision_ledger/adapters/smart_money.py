"""Smart-money adapter.

Phase 1: stand-in via Binance fapi top-account long/short + taker buy/sell.
Phase 2: swap to Nansen / Arkham / on-chain whale flow.
"""
from __future__ import annotations

from . import binance_fapi


def snapshot(symbol: str) -> dict:
    """Return {long_short_ratio, taker_buy_sell, source}."""
    return {
        "long_short_ratio": binance_fapi.long_short_ratio(symbol),
        "taker_buy_sell": binance_fapi.taker_buy_sell(symbol),
        "source": "binance_fapi(top-account)",
    }
