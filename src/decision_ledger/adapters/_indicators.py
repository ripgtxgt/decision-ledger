"""Pure-Python indicator helpers (no numpy/pandas dep).

All functions accept lists of floats and return float | None.
Return None when there's not enough history to compute a stable value.
"""
from __future__ import annotations

from typing import Sequence


def rsi(closes: Sequence[float], period: int = 14) -> float | None:
    if len(closes) < period + 1:
        return None
    deltas = [closes[i + 1] - closes[i] for i in range(len(closes) - 1)]
    gains = [d if d > 0 else 0.0 for d in deltas]
    losses = [-d if d < 0 else 0.0 for d in deltas]
    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period
    for i in range(period, len(deltas)):
        avg_gain = (avg_gain * (period - 1) + gains[i]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i]) / period
    if avg_loss == 0:
        return 100.0
    rs = avg_gain / avg_loss
    return 100.0 - (100.0 / (1.0 + rs))


def adx(highs: Sequence[float], lows: Sequence[float],
        closes: Sequence[float], period: int = 14) -> float | None:
    """Wilder ADX. Needs at least 2*period candles to settle."""
    n = len(closes)
    if not (len(highs) == len(lows) == n) or n < 2 * period + 1:
        return None

    tr_list, plus_dm, minus_dm = [], [], []
    for i in range(1, n):
        tr = max(
            highs[i] - lows[i],
            abs(highs[i] - closes[i - 1]),
            abs(lows[i] - closes[i - 1]),
        )
        up = highs[i] - highs[i - 1]
        down = lows[i - 1] - lows[i]
        plus_dm.append(up if up > down and up > 0 else 0.0)
        minus_dm.append(down if down > up and down > 0 else 0.0)
        tr_list.append(tr)

    def _wilder(values, p):
        out = [sum(values[:p])]
        for v in values[p:]:
            out.append(out[-1] - out[-1] / p + v)
        return out

    tr_s = _wilder(tr_list, period)
    plus_s = _wilder(plus_dm, period)
    minus_s = _wilder(minus_dm, period)

    plus_di = [100.0 * p / t if t else 0.0 for p, t in zip(plus_s, tr_s)]
    minus_di = [100.0 * m / t if t else 0.0 for m, t in zip(minus_s, tr_s)]

    dx = []
    for p, m in zip(plus_di, minus_di):
        s = p + m
        dx.append(100.0 * abs(p - m) / s if s else 0.0)

    if len(dx) < period:
        return None
    adx_v = sum(dx[:period]) / period
    for d in dx[period:]:
        adx_v = (adx_v * (period - 1) + d) / period
    return adx_v


def vol_ratio(volumes: Sequence[float], lookback: int = 24) -> float | None:
    """Current candle volume / mean(last lookback closed candles).

    Assumes the LAST element is the in-flight candle and excludes it from the mean.
    """
    if len(volumes) < lookback + 1:
        return None
    base = sum(volumes[-(lookback + 1):-1]) / lookback
    if base == 0:
        return None
    return volumes[-1] / base


def ob_imbalance(bids: list, asks: list) -> float:
    """(bid_vol - ask_vol) / (bid_vol + ask_vol) across provided depth levels."""
    bid_vol = sum(float(b[1]) for b in bids)
    ask_vol = sum(float(a[1]) for a in asks)
    tot = bid_vol + ask_vol
    return (bid_vol - ask_vol) / tot if tot else 0.0
