"""Passive market-snapshot log for the decision-ledger.

A snapshot here is the same shape as core.snapshot.build() output, but
written to its own JSONL (data/snapshots.jsonl) without a decision wrapper.
This is what the systemd timer fires every 30m to accumulate the market
context corpus, separate from data/decisions.jsonl (which is reserved for
actual reasoned positions).
"""
from __future__ import annotations

import json
import os

from . import snapshot as snapshot_mod

_DATA_DIR = os.path.normpath(
    os.path.join(os.path.dirname(__file__), "..", "..", "..", "data")
)
_SNAPSHOTS = os.path.join(_DATA_DIR, "snapshots.jsonl")


def append(symbol: str, snap: dict | None = None) -> dict:
    """Build (or accept injected) snapshot and append it to snapshots.jsonl.

    Returns the snapshot dict that was written. Same `snap=` injection hook
    as recorder.record() for tests / replay.
    """
    snap = snap if snap is not None else snapshot_mod.build(symbol)
    if snap.get("symbol") != symbol:
        raise ValueError(
            f"snap['symbol']={snap.get('symbol')!r} != arg symbol={symbol!r}"
        )
    os.makedirs(_DATA_DIR, exist_ok=True)
    with open(_SNAPSHOTS, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(snap, ensure_ascii=False) + "\n")
    return snap
