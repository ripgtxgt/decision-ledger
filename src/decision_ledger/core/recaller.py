"""Step 4 of 1/2/3/4: recall top-k similar lessons for the current context.

Phase 1: tag-overlap scoring (coin / direction / RSI zone / F&G zone /
failure-reason flags). Same bucketing as reflector.py so context tags align
with lesson tags. Strict coin filter for MVP. Phase 3 will swap to embeddings.
"""
from __future__ import annotations

import json
import os

_DATA_DIR = os.path.normpath(
    os.path.join(os.path.dirname(__file__), "..", "..", "..", "data")
)
_LESSONS = os.path.join(_DATA_DIR, "lessons.jsonl")


def _rsi_zone(rsi):
    if rsi is None:
        return "rsi_unknown"
    if rsi < 30:
        return "rsi_oversold"
    if rsi > 70:
        return "rsi_overbought"
    return "rsi_neutral"


def _fg_zone(v):
    if v is None:
        return "fg_unknown"
    if v < 25:
        return "fg_extreme_fear"
    if v < 45:
        return "fg_fear"
    if v < 55:
        return "fg_neutral"
    if v < 75:
        return "fg_greed"
    return "fg_extreme_greed"


def _context_tags(symbol, direction=None, rsi=None, fear_greed=None,
                  funding=None, long_short_ratio=None):
    tags = ["coin_{}".format(symbol)]
    if direction:
        tags.append("direction_{}".format(direction))
    if rsi is not None:
        tags.append(_rsi_zone(rsi))
    if fear_greed is not None:
        tags.append(_fg_zone(fear_greed))
    if direction == "long" and long_short_ratio is not None and long_short_ratio > 1.5:
        tags.append("fail_crowded_long_at_entry")
    if direction == "short" and long_short_ratio is not None and long_short_ratio < 0.7:
        tags.append("fail_crowded_short_at_entry")
    if direction == "long" and funding is not None and funding > 0.0003:
        tags.append("fail_high_positive_funding_at_long_entry")
    if direction == "short" and funding is not None and funding < -0.0003:
        tags.append("fail_high_negative_funding_at_short_entry")
    if direction == "long" and rsi is not None and rsi > 70:
        tags.append("fail_long_into_overbought")
    if direction == "short" and rsi is not None and rsi < 30:
        tags.append("fail_short_into_oversold")
    return tags


def _iter_lessons():
    if not os.path.exists(_LESSONS):
        return
    with open(_LESSONS, "r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            yield json.loads(line)


def recall(symbol, direction=None, rsi=None, fear_greed=None,
           funding=None, long_short_ratio=None, k=5, agent_id=None):
    """Returns top-k matching lesson records.

    Score = number of overlapping tags between current context and lesson.
    Strict coin filter (symbol must match). Lessons with 0 overlap are dropped.
    Optional agent_id filter restricts to lessons emitted by that agent's
    decisions so each model compounds from its own mistakes.
    Sort: score desc, then created_at desc (most recent wins ties).
    """
    ctx = set(_context_tags(symbol, direction, rsi, fear_greed,
                            funding, long_short_ratio))

    scored = []
    for lesson in _iter_lessons():
        if lesson.get("symbol") != symbol:
            continue
        if agent_id is not None and lesson.get("agent_id") != agent_id:
            continue
        ltags = set(lesson.get("tags", []))
        overlap = ctx & ltags
        if not overlap:
            continue
        scored.append({
            "score": len(overlap),
            "matched_tags": sorted(overlap),
            "lesson": lesson,
        })

    scored.sort(key=lambda r: r["lesson"].get("created_at", ""), reverse=True)
    scored.sort(key=lambda r: r["score"], reverse=True)

    return scored[:k]
