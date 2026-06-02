"""Step 2 of 1/2/3/4: classify pending decisions whose horizon has elapsed.

verdict in {correct, wrong, no-move}, based on direction + target hit +
% move from entry. Appends data/outcomes.jsonl AND rewrites
data/decisions.jsonl with updated status in place.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone

from . import snapshot as snapshot_mod

_DATA_DIR = os.path.normpath(
    os.path.join(os.path.dirname(__file__), "..", "..", "..", "data")
)
_DECISIONS = os.path.join(_DATA_DIR, "decisions.jsonl")
_OUTCOMES = os.path.join(_DATA_DIR, "outcomes.jsonl")

_HORIZON_SECONDS = {
    "30m": 30 * 60,
    "4h": 4 * 3600,
    "24h": 24 * 3600,
    "72h": 72 * 3600,
    "7d": 7 * 86400,
}
_NO_MOVE_PCT = 0.5


def _parse_iso(ts: str) -> datetime:
    return datetime.fromisoformat(ts.replace("Z", "+00:00"))


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso_now() -> str:
    return _now().isoformat(timespec="seconds").replace("+00:00", "Z")


def _entry_price(snap):
    if not snap:
        return None
    spot = snap.get("spot") or {}
    fapi = snap.get("fapi") or {}
    p = spot.get("price") if spot.get("price") is not None else fapi.get("price")
    return float(p) if p is not None else None


def _classify(direction, entry, exit_price, target):
    pnl_pct = (exit_price - entry) / entry * 100.0
    if direction == "long":
        move_in_favor = pnl_pct
    elif direction == "short":
        move_in_favor = -pnl_pct
    else:
        return ("no-move", pnl_pct) if abs(pnl_pct) < _NO_MOVE_PCT else ("wrong", pnl_pct)

    if abs(move_in_favor) < _NO_MOVE_PCT:
        return "no-move", pnl_pct

    if target is not None:
        hit = (direction == "long" and exit_price >= target) or \
              (direction == "short" and exit_price <= target)
        if hit:
            return "correct", pnl_pct
        if move_in_favor > _NO_MOVE_PCT:
            return "correct", pnl_pct
        return "wrong", pnl_pct

    return ("correct", pnl_pct) if move_in_favor > 0 else ("wrong", pnl_pct)


def run(force=False, decision_id=None, price_provider=None):
    """Walk decisions.jsonl, classify each pending decision whose horizon has
    elapsed (or all targeted ones if force=True). Append outcomes.jsonl,
    rewrite decisions.jsonl with new status. Returns list of new outcomes.

    price_provider(symbol)->float|None lets tests inject without network.
    """
    if not os.path.exists(_DECISIONS):
        return []

    if price_provider is None:
        def price_provider(symbol):
            return _entry_price(snapshot_mod.build(symbol))

    decisions = []
    with open(_DECISIONS, "r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            decisions.append(json.loads(line))

    now = _now()
    new_outcomes = []

    for dec in decisions:
        if dec.get("status") != "pending":
            continue
        if decision_id and dec["id"] != decision_id:
            continue

        horizon_sec = _HORIZON_SECONDS.get(dec.get("horizon", "24h"), 86400)
        elapsed = (now - _parse_iso(dec["created_at"])).total_seconds()
        if not force and elapsed < horizon_sec:
            continue

        entry = _entry_price(dec.get("snapshot"))
        if entry is None:
            continue

        try:
            exit_price = price_provider(dec["symbol"])
        except Exception as e:  # noqa: BLE001 - feed-level isolation
            new_outcomes.append({
                "decision_id": dec["id"],
                "reviewed_at": _iso_now(),
                "error": "{}: {}".format(type(e).__name__, e),
            })
            continue

        if exit_price is None:
            new_outcomes.append({
                "decision_id": dec["id"],
                "reviewed_at": _iso_now(),
                "error": "price_provider_returned_none",
            })
            continue

        verdict, pnl_pct = _classify(
            dec["direction"], entry, float(exit_price), dec.get("target")
        )
        outcome = {
            "decision_id": dec["id"],
            "reviewed_at": _iso_now(),
            "symbol": dec["symbol"],
            "direction": dec["direction"],
            "entry_price": entry,
            "exit_price": float(exit_price),
            "target": dec.get("target"),
            "pnl_pct": round(pnl_pct, 4),
            "verdict": verdict,
            "horizon": dec["horizon"],
            "forced": force,
            "agent_id": dec.get("agent_id"),
        }
        new_outcomes.append(outcome)
        dec["status"] = verdict

    if new_outcomes:
        with open(_DECISIONS, "w", encoding="utf-8") as fh:
            for d in decisions:
                fh.write(json.dumps(d, ensure_ascii=False) + "\n")
        os.makedirs(_DATA_DIR, exist_ok=True)
        with open(_OUTCOMES, "a", encoding="utf-8") as fh:
            for o in new_outcomes:
                fh.write(json.dumps(o, ensure_ascii=False) + "\n")

    return new_outcomes
