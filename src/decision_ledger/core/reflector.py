"""Step 3 of 1/2/3/4: turn wrong decisions into structured lessons.

Tags: coin / direction / RSI zone / F&G zone / failure-reason flags.
Writes data/lessons.jsonl + updates data/index.json tag-to-lessons map.
"""
from __future__ import annotations

import json
import os
import secrets
from datetime import datetime, timezone

_DATA_DIR = os.path.normpath(
    os.path.join(os.path.dirname(__file__), "..", "..", "..", "data")
)
_DECISIONS = os.path.join(_DATA_DIR, "decisions.jsonl")
_OUTCOMES = os.path.join(_DATA_DIR, "outcomes.jsonl")
_LESSONS = os.path.join(_DATA_DIR, "lessons.jsonl")
_INDEX = os.path.join(_DATA_DIR, "index.json")


def _iso_now():
    return datetime.now(timezone.utc).isoformat(
        timespec="seconds"
    ).replace("+00:00", "Z")


def _new_id():
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return "les_{}_{}".format(stamp, secrets.token_hex(2))


def _rsi_zone(rsi):
    if rsi is None:
        return "rsi_unknown"
    if rsi < 30:
        return "rsi_oversold"
    if rsi > 70:
        return "rsi_overbought"
    return "rsi_neutral"


def _fg_zone(fg):
    if not fg or fg.get("value") is None:
        return "fg_unknown"
    v = fg["value"]
    if v < 25:
        return "fg_extreme_fear"
    if v < 45:
        return "fg_fear"
    if v < 55:
        return "fg_neutral"
    if v < 75:
        return "fg_greed"
    return "fg_extreme_greed"


def _failure_reasons(dec, out):
    snap = dec.get("snapshot") or {}
    fapi = snap.get("fapi") or {}
    spot = snap.get("spot") or {}
    direction = dec.get("direction")
    pnl = out.get("pnl_pct") or 0.0
    ls = fapi.get("long_short_ratio")
    funding = fapi.get("funding")
    rsi = spot.get("rsi")

    reasons = []
    if direction == "long" and ls is not None and ls > 1.5:
        reasons.append("crowded_long_at_entry")
    if direction == "short" and ls is not None and ls < 0.7:
        reasons.append("crowded_short_at_entry")
    if direction == "long" and funding is not None and funding > 0.0003:
        reasons.append("high_positive_funding_at_long_entry")
    if direction == "short" and funding is not None and funding < -0.0003:
        reasons.append("high_negative_funding_at_short_entry")
    if direction == "long" and rsi is not None and rsi > 70:
        reasons.append("long_into_overbought")
    if direction == "short" and rsi is not None and rsi < 30:
        reasons.append("short_into_oversold")
    if abs(pnl) > 5:
        reasons.append("large_adverse_move")
    return reasons


def _load_index():
    if os.path.exists(_INDEX):
        try:
            with open(_INDEX, "r", encoding="utf-8") as fh:
                data = json.load(fh)
                return data if isinstance(data, dict) else {}
        except (json.JSONDecodeError, OSError):
            return {}
    return {}


def _save_index(idx):
    os.makedirs(_DATA_DIR, exist_ok=True)
    with open(_INDEX, "w", encoding="utf-8") as fh:
        json.dump(idx, fh, ensure_ascii=False, indent=2)


def _iter_jsonl(path):
    if not os.path.exists(path):
        return
    with open(path, "r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            yield json.loads(line)


def run(also_correct=False):
    """Walk outcomes.jsonl, generate a lesson for every wrong (and optionally
    correct) outcome not yet reflected on. Idempotent via index.json's
    reflected_outcomes list. Returns list of new lessons.
    """
    idx = _load_index()
    reflected = set(idx.get("reflected_outcomes", []))
    tag_map = idx.get("tag_to_lessons", {})

    decisions_by_id = {d["id"]: d for d in _iter_jsonl(_DECISIONS)}

    new_lessons = []
    for out in _iter_jsonl(_OUTCOMES):
        oid = out.get("decision_id")
        if not oid or oid in reflected:
            continue
        verdict = out.get("verdict")
        if verdict == "wrong" or (also_correct and verdict == "correct"):
            pass
        else:
            continue
        dec = decisions_by_id.get(oid)
        if not dec:
            continue

        snap = dec.get("snapshot") or {}
        spot = snap.get("spot") or {}
        fapi = snap.get("fapi") or {}
        fg = snap.get("fear_greed") or {}

        tags = [
            "coin_{}".format(dec["symbol"]),
            "direction_{}".format(dec["direction"]),
            "verdict_{}".format(verdict),
            _rsi_zone(spot.get("rsi")),
            _fg_zone(snap.get("fear_greed")),
        ]
        reasons = _failure_reasons(dec, out)
        tags.extend("fail_{}".format(r) for r in reasons)

        agent_id = dec.get("agent_id") or out.get("agent_id")
        if agent_id:
            tags.append("agent_{}".format(agent_id))
        lesson = {
            "id": _new_id(),
            "created_at": _iso_now(),
            "decision_id": oid,
            "agent_id": agent_id,
            "verdict": verdict,
            "symbol": dec["symbol"],
            "direction": dec["direction"],
            "horizon": dec["horizon"],
            "pnl_pct": out.get("pnl_pct"),
            "tags": tags,
            "failure_reasons": reasons,
            "takeaway": (
                "avoid {} on {} when ".format(dec["direction"], dec["symbol"])
                + "+".join(reasons) if reasons else
                "verdict={} pnl={:+.2f}% on {} {}".format(
                    verdict, out.get("pnl_pct") or 0.0,
                    dec["direction"], dec["symbol"])
            ),
            "snapshot_excerpt": {
                "basis": snap.get("basis"),
                "rsi_spot": spot.get("rsi"),
                "rsi_fapi": fapi.get("rsi"),
                "fear_greed": fg.get("value") if fg else None,
                "long_short_ratio": fapi.get("long_short_ratio"),
                "funding": fapi.get("funding"),
            },
        }
        new_lessons.append(lesson)
        reflected.add(oid)
        for t in tags:
            tag_map.setdefault(t, []).append(lesson["id"])

    if new_lessons:
        os.makedirs(_DATA_DIR, exist_ok=True)
        with open(_LESSONS, "a", encoding="utf-8") as fh:
            for lesson in new_lessons:
                fh.write(json.dumps(lesson, ensure_ascii=False) + "\n")
        idx["reflected_outcomes"] = sorted(reflected)
        idx["tag_to_lessons"] = tag_map
        _save_index(idx)

        try:
            from . import vector_store
            for lesson in new_lessons:
                vector_store.upsert_lesson(lesson)
        except Exception as e:  # noqa: BLE001 - vector index is best-effort
            print(f"[reflector] vector_store upsert skipped: {e}")

    return new_lessons
