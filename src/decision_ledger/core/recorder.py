"""Step 1 of 1/2/3/4: persist a Decision record to data/decisions.jsonl.

A Decision = snapshot + reasoning + predicted direction + target + horizon.
IDs are time-sortable and human-readable: dec_YYYYMMDDTHHMMSSZ_SYMBOL_NNNN.
"""
from __future__ import annotations

import json
import os
import secrets
from datetime import datetime, timezone

from . import snapshot as snapshot_mod

_VALID_DIRS = {"long", "short", "neutral"}
_VALID_HORIZONS = {"30m", "4h", "24h", "72h", "7d"}

_DATA_DIR = os.path.normpath(
    os.path.join(os.path.dirname(__file__), "..", "..", "..", "data")
)
_DECISIONS = os.path.join(_DATA_DIR, "decisions.jsonl")


def _new_id(symbol: str) -> str:
    now = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return f"dec_{now}_{symbol}_{secrets.token_hex(2)}"


def record(symbol: str, direction: str, target: float | None,
           horizon: str, reasoning: str,
           snap: dict | None = None,
           agent_id: str | None = None,
           prompt_version: str | None = None) -> dict:
    """Append a Decision to decisions.jsonl. Return the full record.

    `snap` is optional - callers can inject a pre-built snapshot (for tests
    or replay); when None we call snapshot.build(symbol) live.
    `prompt_version` is recorded when supplied so downstream backtests can
    filter by which system prompt produced the call (e.g. "v3").
    """
    if direction not in _VALID_DIRS:
        raise ValueError(f"direction must be one of {_VALID_DIRS}, got {direction!r}")
    if horizon not in _VALID_HORIZONS:
        raise ValueError(f"horizon must be one of {_VALID_HORIZONS}, got {horizon!r}")

    snap = snap if snap is not None else snapshot_mod.build(symbol)
    record_dict = {
        "id": _new_id(symbol),
        "created_at": snap["ts"],
        "symbol": symbol,
        "direction": direction,
        "target": target,
        "horizon": horizon,
        "reasoning": reasoning,
        "snapshot": snap,
        "agent_id": agent_id,
        "status": "pending",  # reviewer flips to correct|wrong|no-move
    }
    if prompt_version is not None:
        record_dict["prompt_version"] = prompt_version
    os.makedirs(_DATA_DIR, exist_ok=True)
    with open(_DECISIONS, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(record_dict, ensure_ascii=False) + "\n")
    return record_dict
