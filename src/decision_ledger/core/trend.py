"""Trend enrichment for live decisions.

Adds a `trend` block to a snapshot from history in data/snapshots.jsonl, looking
STRICTLY before the snap's own ts so trend metrics never peek at the future.

The v3 prompt's three regime gates (short-at-high demote, 30d capitulation veto,
long-at-high neutral) depend on this block; when it's missing the prompt falls
back to v2 behaviour. We refuse to emit each metric unless the available
history covers enough of the lookback window — better to be silent than to
mislabel a 5d sample as a 30d one.

trend schema (any field may be omitted):
  pct_chg_14d
  pct_chg_30d
  dist_from_14d_high_pct   (<=0)
  dist_from_14d_low_pct    (>=0)
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timedelta

_DATA_DIR = os.path.normpath(
    os.path.join(os.path.dirname(__file__), "..", "..", "..", "data")
)
_SNAPSHOTS = os.path.join(_DATA_DIR, "snapshots.jsonl")

_W14 = timedelta(days=14)
_W30 = timedelta(days=30)

# Minimum span (in days) the loaded history must cover before we trust the
# metric label. Backfill at 4h cadence easily clears these; cold-start does not.
_MIN_SPAN_14D = 12
_MIN_SPAN_30D = 25


def _parse_ts(s):
    if not s:
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None


def _entry_price(snap: dict):
    spot = snap.get("spot") or {}
    p = spot.get("price")
    if isinstance(p, (int, float)) and p > 0:
        return float(p)
    fapi = snap.get("fapi") or {}
    p = fapi.get("price")
    if isinstance(p, (int, float)) and p > 0:
        return float(p)
    return None


def _load_history(symbol: str, before: datetime, window: timedelta):
    """Return [(ts, price)] for `symbol` strictly before `before`, within `window`."""
    if not os.path.exists(_SNAPSHOTS):
        return []
    cutoff = before - window
    rows = []
    with open(_SNAPSHOTS, "r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            if r.get("symbol") != symbol:
                continue
            ts = _parse_ts(r.get("ts"))
            if ts is None or ts >= before or ts < cutoff:
                continue
            px = _entry_price(r)
            if px is None:
                continue
            rows.append((ts, px))
    rows.sort()
    return rows


def enrich(snap: dict) -> dict:
    """Return snap (or a shallow copy) with a `trend` block when computable."""
    sym = snap.get("symbol")
    if sym not in ("BTC", "ETH"):
        return snap
    now = _parse_ts(snap.get("ts"))
    px_now = _entry_price(snap)
    if now is None or px_now is None:
        return snap

    win30 = _load_history(sym, before=now, window=_W30)
    if not win30:
        return snap

    trend: dict = {}

    span30 = (now - win30[0][0]).days
    if span30 >= _MIN_SPAN_30D:
        ref_30d = win30[0][1]
        trend["pct_chg_30d"] = round((px_now - ref_30d) / ref_30d * 100, 2)

    win14 = [(t, p) for t, p in win30 if t >= now - _W14]
    if win14 and (now - win14[0][0]).days >= _MIN_SPAN_14D:
        ref_14d = win14[0][1]
        prices14 = [p for _, p in win14] + [px_now]
        hi = max(prices14)
        lo = min(prices14)
        trend["pct_chg_14d"] = round((px_now - ref_14d) / ref_14d * 100, 2)
        trend["dist_from_14d_high_pct"] = round((px_now - hi) / hi * 100, 2)
        trend["dist_from_14d_low_pct"] = round((px_now - lo) / lo * 100, 2)

    if not trend:
        return snap
    enriched = dict(snap)
    enriched["trend"] = trend
    return enriched
