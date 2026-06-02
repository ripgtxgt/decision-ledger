"""Backtest / replay tool for decision-ledger.

Replays historical snapshots from data/snapshots.jsonl through a strategy
callable, then classifies the verdict by looking ahead to a future snapshot
whose `ts` is >= entry_ts + horizon. No LLM calls; designed to be a fast,
deterministic harness for prompt + horizon calibration.

Default strategy is a tiny rule (`baseline_rsi_funding`). Pass your own
`strategy(snap, symbol, horizon) -> {direction, target}` to backtest a
custom rule. To replay actual past LLM decisions, use `replay_decisions()`
which reads data/decisions.jsonl and computes per-(agent, horizon) hit-rates
against the snapshot log without waiting on systemd review timers.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timedelta

from . import reviewer as reviewer_mod

_DATA_DIR = os.path.normpath(
    os.path.join(os.path.dirname(__file__), "..", "..", "..", "data")
)
_SNAPSHOTS = os.path.join(_DATA_DIR, "snapshots.jsonl")
_DECISIONS = os.path.join(_DATA_DIR, "decisions.jsonl")
_MACRO = os.path.join(_DATA_DIR, "macro_calendar.json")

_HORIZON_HOURS = {"30m": 0.5, "4h": 4, "24h": 24, "72h": 72, "7d": 168}


def _load_macro_events():
    if not os.path.exists(_MACRO):
        return []
    with open(_MACRO, "r", encoding="utf-8") as fh:
        cal = json.load(fh)
    out = []
    for e in cal.get("events", []):
        try:
            out.append(_parse_iso(e["date"]))
        except (KeyError, ValueError):
            continue
    return out


def _in_macro_window(entry_ts, shield_hours, events):
    if shield_hours <= 0 or not events:
        return False
    end = entry_ts + timedelta(hours=shield_hours)
    for ev in events:
        if entry_ts <= ev <= end:
            return True
    return False


def _parse_iso(ts):
    return datetime.fromisoformat(ts.replace("Z", "+00:00"))


def _entry_price(snap):
    if not snap:
        return None
    spot = snap.get("spot") or {}
    fapi = snap.get("fapi") or {}
    p = spot.get("price") if spot.get("price") is not None else fapi.get("price")
    return float(p) if p is not None else None


def _iter_jsonl(path):
    if not os.path.exists(path):
        return
    with open(path, "r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            yield json.loads(line)


def baseline_rsi_funding(snap, symbol, horizon):
    """Mean-reversion baseline: contra crowd + extremes."""
    spot = snap.get("spot") or {}
    fapi = snap.get("fapi") or {}
    rsi = spot.get("rsi")
    funding = fapi.get("funding")
    entry = _entry_price(snap)
    if entry is None or rsi is None:
        return {"direction": "neutral", "target": None}
    if rsi < 35 and (funding is None or funding <= 0):
        return {"direction": "long", "target": entry * 1.015}
    if rsi > 65 and (funding is None or funding >= 0):
        return {"direction": "short", "target": entry * 0.985}
    return {"direction": "neutral", "target": None}


def _exit_price_after(snapshots, symbol, entry_ts, horizon_hours):
    threshold = entry_ts + timedelta(hours=horizon_hours)
    for s in snapshots:
        if s.get("symbol") != symbol:
            continue
        try:
            ts = _parse_iso(s["ts"])
        except (KeyError, ValueError):
            continue
        if ts >= threshold:
            return _entry_price(s), s
    return None, None


def backtest_strategy(symbol, horizon="24h", strategy=baseline_rsi_funding,
                      snapshots=None, macro_shield_hours=0):
    if horizon not in _HORIZON_HOURS:
        raise ValueError("horizon must be in {}".format(sorted(_HORIZON_HOURS)))
    horizon_h = _HORIZON_HOURS[horizon]

    snaps = snapshots if snapshots is not None else list(_iter_jsonl(_SNAPSHOTS))
    snaps_sym = [s for s in snaps if s.get("symbol") == symbol]
    snaps_sym.sort(key=lambda s: s.get("ts", ""))

    events = _load_macro_events() if macro_shield_hours > 0 else []

    trades = []
    correct = wrong = no_move = neutral = macro_skipped = 0
    pnl_total = 0.0

    for i, snap in enumerate(snaps_sym):
        try:
            entry_ts = _parse_iso(snap["ts"])
        except (KeyError, ValueError):
            continue
        decision = strategy(snap, symbol, horizon)
        direction = decision.get("direction")
        target = decision.get("target")
        entry = _entry_price(snap)
        if entry is None or direction is None:
            continue
        if direction == "neutral":
            neutral += 1
            continue

        if _in_macro_window(entry_ts, macro_shield_hours, events):
            macro_skipped += 1
            continue

        exit_price, exit_snap = _exit_price_after(
            snaps_sym[i + 1:], symbol, entry_ts, horizon_h
        )
        if exit_price is None:
            continue

        verdict, pnl_pct = reviewer_mod._classify(
            direction, entry, float(exit_price), target
        )
        pnl_total += pnl_pct if direction == "long" else -pnl_pct
        if verdict == "correct":
            correct += 1
        elif verdict == "wrong":
            wrong += 1
        else:
            no_move += 1
        trades.append({
            "entry_ts": snap["ts"],
            "exit_ts": exit_snap.get("ts") if exit_snap else None,
            "direction": direction,
            "entry": entry,
            "exit": float(exit_price),
            "target": target,
            "pnl_pct": round(pnl_pct, 4),
            "verdict": verdict,
        })

    total = correct + wrong + no_move
    hit_rate = (correct / total) if total else 0.0
    return {
        "symbol": symbol,
        "horizon": horizon,
        "strategy": getattr(strategy, "__name__", "anonymous"),
        "macro_shield_hours": macro_shield_hours,
        "trades": trades,
        "stats": {
            "n_signals": total,
            "neutral": neutral,
            "macro_skipped": macro_skipped,
            "correct": correct,
            "wrong": wrong,
            "no_move": no_move,
            "hit_rate": round(hit_rate, 4),
            "pnl_sum_pct": round(pnl_total, 4),
        },
    }


def replay_decisions(symbol=None, horizon=None, agent_id=None,
                     decisions=None, snapshots=None):
    """Score every past decision against the snapshot log. No live prices."""
    decs = decisions if decisions is not None else list(_iter_jsonl(_DECISIONS))
    snaps = snapshots if snapshots is not None else list(_iter_jsonl(_SNAPSHOTS))
    snaps_sorted = sorted(
        (s for s in snaps if "ts" in s and "symbol" in s),
        key=lambda s: s["ts"],
    )

    buckets = {}
    skipped = 0
    for dec in decs:
        if symbol and dec.get("symbol") != symbol:
            continue
        if horizon and dec.get("horizon") != horizon:
            continue
        if agent_id and dec.get("agent_id") != agent_id:
            continue
        h = dec.get("horizon")
        if h not in _HORIZON_HOURS:
            skipped += 1
            continue
        try:
            entry_ts = _parse_iso(dec["created_at"])
        except (KeyError, ValueError):
            skipped += 1
            continue
        entry = _entry_price(dec.get("snapshot") or {})
        if entry is None:
            skipped += 1
            continue

        exit_price, _exit_snap = _exit_price_after(
            snaps_sorted, dec["symbol"], entry_ts, _HORIZON_HOURS[h]
        )
        if exit_price is None:
            skipped += 1
            continue

        verdict, pnl_pct = reviewer_mod._classify(
            dec["direction"], entry, float(exit_price), dec.get("target")
        )
        key = (dec.get("agent_id") or "unknown",
               dec["symbol"],
               dec["horizon"])
        b = buckets.setdefault(key, {
            "agent_id": key[0], "symbol": key[1], "horizon": key[2],
            "correct": 0, "wrong": 0, "no_move": 0, "neutral": 0,
            "pnl_sum_pct": 0.0,
        })
        if dec["direction"] == "neutral":
            b["neutral"] += 1
        elif verdict == "correct":
            b["correct"] += 1
        elif verdict == "wrong":
            b["wrong"] += 1
        else:
            b["no_move"] += 1
        b["pnl_sum_pct"] = round(b["pnl_sum_pct"] + pnl_pct, 4)

    leaderboard = []
    for b in buckets.values():
        graded = b["correct"] + b["wrong"] + b["no_move"]
        b["n_graded"] = graded
        b["hit_rate"] = round((b["correct"] / graded) if graded else 0.0, 4)
        leaderboard.append(b)
    leaderboard.sort(
        key=lambda r: (r["hit_rate"], r["pnl_sum_pct"]), reverse=True
    )
    return {
        "filter": {"symbol": symbol, "horizon": horizon, "agent_id": agent_id},
        "skipped": skipped,
        "leaderboard": leaderboard,
    }
