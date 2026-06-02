"""Step 0 of 1/2/3/4: LLM-driven decision proposal.

Multi-model fan-out — each registered model proposes ONE decision per
(symbol, horizon). Records land in decisions.jsonl tagged with `agent_id` so
reviewer/reflector/recaller can compound per-model lessons and a leaderboard.

Routing by model id prefix:
  claude-*  -> local OpenClaw proxy at 127.0.0.1:3457 (Anthropic-only by design)
  gemini-*  -> Google's OpenAI-compat endpoint, Bearer GOOGLE_API_KEY

Cross-vendor lineup gives lesson_index real diversity — Opus vs Sonnet vs
Haiku vs Gemini, all graded by the same reviewer.
"""
from __future__ import annotations

import json
import re
import urllib.request

from . import _secrets
from .core import recorder, recaller, trend
from .core import snapshot as snapshot_mod

_secrets.load()

# Bumped 2026-05-20 — moved live decisions from v1 (baseline) to v3 (mean-rev +
# trend regime gates). See scripts/prompt_calibration.py + n=600 backtest run
# 2026-05-20T18:49Z: hit 75% / pnl +32.49% / ex-cluster +17.48% vs v2 −4.13%.
PROMPT_VERSION = "v3"

_PROXY_URL = "http://127.0.0.1:3457/v1/chat/completions"
_GOOGLE_URL = (
    "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"
)
_HTTP_TIMEOUT = 60.0

# Active lineup. Add/remove models here.
MODELS: list[str] = [
    "claude-opus-4-7",
    "claude-sonnet-4-6",
    "claude-haiku-4-5-20251001",
    "gemini-2.5-flash",
]

# Short, stable agent_id (drops the date suffix on haiku so dashboards stay tidy).
_AGENT_ID = {
    "claude-opus-4-7": "claude-opus-4-7",
    "claude-sonnet-4-6": "claude-sonnet-4-6",
    "claude-haiku-4-5-20251001": "claude-haiku-4-5",
    "gemini-2.5-flash": "gemini-2.5-flash",
}

HORIZONS: list[str] = ["4h", "24h", "72h"]

_HORIZON_TO_HOURS = {"4h": 4, "24h": 24, "72h": 72}


def _system_prompt(horizon: str) -> str:
    """v3 prompt: selective mean-reversion + 3 trend-regime gates.

    Empirical basis from prompt_calibration v3 n=600 (2026-05-20):
      - hit rate 75% (vs v2 60%)
      - pnl +32.49% with ex-cluster +17.48% (v2 ex-cluster −4.13%)
      - 158 capitulation vetoes; 02-05 ETH short (v2's worst at −14.41%)
        correctly demoted to NEUTRAL

    Gates assume snapshot includes a `trend` block (see core.trend.enrich);
    when absent the model is told to skip step 3 and behaves like v2.
    """
    hours = _HORIZON_TO_HOURS.get(horizon, 24)
    return (
        "You are a disciplined crypto futures trader who is selective and "
        f"defaults to NEUTRAL unless an actionable mean-reversion edge is "
        f"present AND the macro trend regime does not invalidate it. "
        f"Propose ONE decision for the next {hours} hours on the given symbol.\n\n"
        "INPUT MAY INCLUDE a `trend` block on the snapshot with: "
        "pct_chg_14d, pct_chg_30d, dist_from_14d_high_pct (<=0 means below high), "
        "dist_from_14d_low_pct (>=0 means above low). "
        "If `trend` is absent or empty, skip step 3 (regime gates).\n\n"
        "Decision framework (apply in order):\n"
        "  1. NEUTRAL by default. Only take direction when at least TWO of these "
        "extremes align:\n"
        "     - RSI<35 oversold or RSI>65 overbought\n"
        "     - Funding sign opposes the crowd "
        "(funding<=0 favors long entry; funding>=0 favors short entry)\n"
        "     - Long/short ratio extreme "
        "(LSR<1 = crowd net short, fade by going long; LSR>3 = crowd net long, fade by going short)\n"
        "     - Taker buy/sell ratio extreme (<0.6 or >1.4)\n"
        "  2. Direction must FADE the crowd. Never momentum-chase at extremes.\n"
        "  3. TREND REGIME GATES (apply ONLY when `trend` block is present):\n"
        "     a. SHORT-AT-HIGH FILTER: if SHORT and dist_from_14d_high_pct >= -5% "
        "(price within 5% of 14d high), DEMOTE to NEUTRAL unless 3+ extremes align. "
        "Empirical basis: rsi_overbought shorts pinned near 14d highs went 5/8 = 62% "
        "wrong in v2 n=300 — squeeze territory, not mean-reversion.\n"
        "     b. 30D CAPITULATION VETO: if SHORT and pct_chg_30d <= -25% "
        "(price already crashed >=25% in 30d), force NEUTRAL — this is "
        "capitulation, not normal mean-reversion. Empirical basis: ETH "
        "2026-02-05 short was the single worst v2 trade (-14.41% squeeze) "
        "with pct_chg_30d -44.59%; the 3 successful preceding ETH shorts had "
        "pct_chg_30d of -5.85% / -8.91% / -19.09% — trend was still extending.\n"
        "     c. LONG-AT-HIGH SANITY: if LONG and dist_from_14d_high_pct >= -3%, "
        "this is momentum-chasing not mean-reversion -> NEUTRAL.\n"
        "  4. Target = entry * (1 +/- 1.5%) for normal entries; widen to 2.5% only when 3+ extremes align.\n"
        "  5. If macro_phase indicates 'imminent' or 'active', force NEUTRAL.\n"
        "  6. Apply lessons: each prior loss tagged 'trend_chase' or 'long_at_high_rsi' is a hard veto.\n\n"
        "Reply with a SINGLE JSON object and nothing else (no markdown fences, no prose):\n"
        "  direction: one of \"long\", \"short\", \"neutral\"\n"
        "  target: numeric target price (USD) for the symbol, or null if neutral\n"
        f"  horizon_h: integer, fixed at {hours} for this call\n"
        "  reasoning: 1-3 short sentences naming aligned extremes AND any trend "
        "regime check (e.g. 'short setup but price within 2% of 14d high -> neutral')\n"
        "  tags: array of 3-6 short snake_case tags "
        "(e.g. rsi_oversold, fade_crowd, short_at_high_veto, trend_gate_pass)\n\n"
        "Be selective. A neutral call is correct when no edge exists or when "
        "trend regime invalidates a textbook mean-reversion setup."
    )

_JSON_RE = re.compile(r"\{.*\}", re.DOTALL)


def _route(model: str) -> tuple[str, dict]:
    """Return (endpoint_url, request_headers) for a given model id.

    claude-* routes to the local OpenClaw proxy (no auth header needed).
    gemini-* / google/* routes to Google's OpenAI-compat endpoint with a
    Bearer GOOGLE_API_KEY header.
    """
    headers = {"Content-Type": "application/json"}
    if model.startswith("gemini-") or model.startswith("google/"):
        headers["Authorization"] = "Bearer " + _secrets.require("GOOGLE_API_KEY")
        return _GOOGLE_URL, headers
    return _PROXY_URL, headers


def _chat(model: str, messages: list[dict]) -> str:
    """POST to the routed endpoint and return the assistant content."""
    url, headers = _route(model)
    body = json.dumps({
        "model": model,
        "messages": messages,
        "temperature": 0.4,
    }).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers=headers,
    )
    with urllib.request.urlopen(req, timeout=_HTTP_TIMEOUT) as resp:
        if resp.status >= 300:
            raise RuntimeError(f"chat status {resp.status} from {url}")
        payload = json.loads(resp.read().decode("utf-8"))
    choices = payload.get("choices") or []
    if not choices:
        return ""
    return (choices[0].get("message") or {}).get("content") or ""


def _parse(text: str) -> dict | None:
    """Best-effort JSON extraction from a model reply."""
    text = (text or "").strip()
    if text.startswith("```"):
        text = text.strip("`").strip()
        if text.startswith("json"):
            text = text[4:].strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    m = _JSON_RE.search(text)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except json.JSONDecodeError:
        return None


def _build_messages(symbol: str, snap: dict, lessons: list[dict], horizon: str) -> list[dict]:
    lesson_lines: list[str] = []
    for les in lessons[:5]:
        summary = les.get("summary") or les.get("text") or ""
        tags = ",".join(les.get("tags", []))
        lesson_lines.append(f"- {summary} [tags: {tags}]")
    lesson_block = "\n".join(lesson_lines) if lesson_lines else "(no prior lessons yet)"
    payload = {
        "symbol": symbol,
        "horizon": horizon,
        "snapshot": snap,
        "recent_lessons": lesson_block,
    }
    return [
        {"role": "system", "content": _system_prompt(horizon)},
        {"role": "user",
         "content": json.dumps(payload, ensure_ascii=False, default=str)},
    ]


def decide_one(symbol: str, model: str, snap: dict | None = None,
               horizon: str = "24h") -> dict | None:
    """Generate one decision for (symbol, model, horizon). Returns recorded dict or None."""
    if horizon not in HORIZONS:
        raise ValueError(f"horizon must be one of {HORIZONS}, got {horizon!r}")
    snap = snap if snap is not None else snapshot_mod.build(symbol)
    # v3 prompt depends on a trend block; enrich silently degrades to a no-op
    # if history is too thin to honestly emit pct_chg_14d / 30d.
    try:
        snap = trend.enrich(snap)
    except Exception as e:
        print(f"[decider] trend.enrich error ({symbol}): {e}; continuing without trend block")
    agent_id = _AGENT_ID.get(model, model)
    try:
        lessons = recaller.recall(symbol=symbol, k=5, agent_id=agent_id)
    except Exception as e:
        print(f"[decider] recaller error ({symbol}): {e}; continuing without lessons")
        lessons = []
    messages = _build_messages(symbol, snap, lessons, horizon)

    try:
        content = _chat(model, messages)
    except Exception as e:
        print(f"[decider] {model}/{symbol}/{horizon} chat error: {e}")
        return None

    parsed = _parse(content)
    if not parsed:
        print(f"[decider] {model}/{symbol}/{horizon} unparseable reply: {content[:200]!r}")
        return None

    direction = parsed.get("direction")
    if direction not in ("long", "short", "neutral"):
        print(f"[decider] {model}/{symbol}/{horizon} invalid direction: {direction!r}")
        return None

    target = parsed.get("target")
    if target is not None:
        try:
            target = float(target)
        except (TypeError, ValueError):
            target = None

    reasoning = str(parsed.get("reasoning") or "")[:2000]

    rec = recorder.record(
        symbol=symbol,
        direction=direction,
        target=target,
        horizon=horizon,
        reasoning=reasoning,
        snap=snap,
        agent_id=agent_id,
        prompt_version=PROMPT_VERSION,
    )
    return rec


def decide_all(symbol: str, snap: dict | None = None,
               horizons: list[str] | None = None) -> list[dict]:
    """Fan-out: one decision per (model, horizon) for the symbol. Reuses one snapshot."""
    snap = snap if snap is not None else snapshot_mod.build(symbol)
    horizons = horizons if horizons is not None else ["24h"]
    for h in horizons:
        if h not in HORIZONS:
            raise ValueError(f"horizon must be one of {HORIZONS}, got {h!r}")
    out: list[dict] = []
    for model in MODELS:
        for horizon in horizons:
            rec = decide_one(symbol, model, snap=snap, horizon=horizon)
            if rec is not None:
                out.append(rec)
    return out
