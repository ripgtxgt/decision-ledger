"""Local macro-calendar adapter - reads data/macro_calendar.json.

Phase 1f: hand-maintained JSON of FOMC / CPI / NFP / earnings dates.
Returns the next upcoming event and a coarse phase label:
  - 'pre-<KIND>'  if a high-impact event is within 48h
  - 'post-<KIND>' if one passed within last 24h
  - 'calm'        otherwise

Schema returned by `snapshot(now_iso)`:
  {"phase": str, "next_event": {"name","date","kind","hours_until"} | None}
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone

PATH = os.path.normpath(
    os.path.join(os.path.dirname(__file__), "..", "..", "..", "data",
                 "macro_calendar.json")
)
_HIGH_IMPACT = {"FOMC", "CPI", "NFP"}
_PRE_HOURS = 48.0
_POST_HOURS = 24.0


def _parse_iso(s: str) -> datetime:
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    return datetime.fromisoformat(s).astimezone(timezone.utc)


def _load(path: str) -> list:
    if not os.path.exists(path):
        return []
    with open(path, "r", encoding="utf-8") as fh:
        d = json.load(fh)
    return d.get("events", []) if isinstance(d, dict) else []


def snapshot(now_iso: str, *, path=None) -> dict:
    """Return phase + next macro event relative to `now_iso`."""
    now = _parse_iso(now_iso)
    events = _load(path or PATH)

    parsed = []
    for ev in events:
        try:
            parsed.append((_parse_iso(ev["date"]), ev))
        except (KeyError, ValueError):
            continue
    parsed.sort(key=lambda kv: kv[0])

    next_event = None
    for ts, ev in parsed:
        if ts >= now:
            hours = (ts - now).total_seconds() / 3600.0
            next_event = {
                "name": ev.get("name", ""),
                "date": ev.get("date", ""),
                "kind": (ev.get("kind") or "").upper(),
                "hours_until": round(hours, 2),
            }
            break

    phase = "calm"
    if (next_event
            and next_event["kind"] in _HIGH_IMPACT
            and next_event["hours_until"] <= _PRE_HOURS):
        phase = f"pre-{next_event['kind']}"
    else:
        for ts, ev in reversed(parsed):
            if ts >= now:
                continue
            kind = (ev.get("kind") or "").upper()
            if kind not in _HIGH_IMPACT:
                continue
            hours_since = (now - ts).total_seconds() / 3600.0
            if hours_since <= _POST_HOURS:
                phase = f"post-{kind}"
            break

    return {"phase": phase, "next_event": next_event}
