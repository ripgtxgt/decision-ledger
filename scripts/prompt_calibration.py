"""Prompt calibration over historical backfill snapshots.

Samples 30 BTC + 30 ETH evenly across the OKX backfill window (last 18 bars
trimmed so every entry has a 72h forward exit), feeds them to a single LLM
under two prompt variants, then scores each call against the same forward 72h
snapshot exit. Outputs land in data/backtest_runs/ — does NOT touch
decisions.jsonl or outcomes.jsonl, so prod state is untouched.

Usage:
  python3 scripts/prompt_calibration.py --model gemini-2.5-flash --prompt v1
  python3 scripts/prompt_calibration.py --model gemini-2.5-flash --prompt v2

Both runs save a JSON blob with per-sample verdicts + aggregate stats. A
separate `--report` mode loads both runs and prints a comparison table.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone

_HERE = os.path.dirname(os.path.abspath(__file__))
_PROJECT = os.path.dirname(_HERE)
sys.path.insert(0, os.path.join(_PROJECT, "src"))

from decision_ledger import decider as decider_mod  # noqa: E402
from decision_ledger.core import backtest as bt_mod  # noqa: E402
from decision_ledger.core import reviewer as rev_mod  # noqa: E402

_DATA = os.path.join(_PROJECT, "data")
_SNAPSHOTS = os.path.join(_DATA, "snapshots.jsonl")
_OUT_DIR = os.path.join(_DATA, "backtest_runs")

_HORIZON = "72h"
_HORIZON_H = 72
_TRAIL_BARS = 18  # 18 * 4h = 72h tail reserved for scoring

def _prompt_v1(horizon: str) -> str:
    """Pinned baseline prompt. Frozen 2026-05-20 when live decider moved to v3,
    so v1 calibration runs remain reproducible regardless of decider drift."""
    hours = decider_mod._HORIZON_TO_HOURS.get(horizon, 24)
    return (
        "You are a disciplined crypto futures trader. Given a current market snapshot "
        f"and a few lessons from your past trades, propose ONE decision for the next "
        f"{hours} hours on the given symbol.\n\n"
        "Reply with a SINGLE JSON object and nothing else (no markdown fences, no prose):\n"
        "  direction: one of \"long\", \"short\", \"neutral\"\n"
        "  target: numeric target price (USD) for the symbol, or null if neutral\n"
        f"  horizon_h: integer, fixed at {hours} for this call\n"
        "  reasoning: 1-3 short sentences explaining your view\n"
        "  tags: array of 3-6 short snake_case tags (e.g. rsi_overbought, fg_extreme_greed)\n\n"
        "Be decisive. If signals are mixed and conviction is low, pick neutral."
    )


_PROMPT_V1 = _prompt_v1


def _prompt_v2(horizon: str) -> str:
    """Mean-reversion-biased variant with explicit signal checklist."""
    hours = decider_mod._HORIZON_TO_HOURS.get(horizon, 24)
    return (
        "You are a disciplined crypto futures trader who is selective and "
        f"defaults to NEUTRAL unless an actionable mean-reversion edge is "
        f"present. Propose ONE decision for the next {hours} hours on the "
        "given symbol.\n\n"
        "Decision framework (apply in order):\n"
        "  1. NEUTRAL by default. Only take direction when at least TWO of these "
        "extremes align:\n"
        "     - RSI < 35 (oversold) or RSI > 65 (overbought)\n"
        "     - Funding rate sign opposes the crowd "
        "(funding<=0 favors long entry; funding>=0 favors short entry)\n"
        "     - Long/short ratio extreme "
        "(LSR<1 = crowd net short, fade by going long; LSR>3 = crowd net long, fade by going short)\n"
        "     - Taker buy/sell ratio extreme "
        "(<0.6 capitulation flow; >1.4 euphoric flow)\n"
        "  2. Direction must FADE the crowd. Never momentum-chase at extremes.\n"
        "  3. Target = entry * (1 +/- 1.5%) for normal entries; widen to 2.5% only when 3+ extremes align.\n"
        "  4. If macro_phase indicates 'imminent' or 'active', force NEUTRAL — wait for post-event clarity.\n"
        "  5. Apply lessons: each prior loss tagged 'trend_chase' or 'long_at_high_rsi' is a hard veto on that setup.\n\n"
        "Reply with a SINGLE JSON object and nothing else (no markdown fences, no prose):\n"
        "  direction: one of \"long\", \"short\", \"neutral\"\n"
        "  target: numeric target price (USD) for the symbol, or null if neutral\n"
        f"  horizon_h: integer, fixed at {hours} for this call\n"
        "  reasoning: 1-3 short sentences naming the extremes that aligned (or why neutral)\n"
        "  tags: array of 3-6 short snake_case tags "
        "(e.g. rsi_oversold, funding_negative, fade_crowd, mean_reversion)\n\n"
        "Be selective. A neutral call is correct when no edge exists."
    )


def _prompt_v3(horizon: str) -> str:
    """v2 + trend regime gates to suppress the 'short near 14d high' failure
    mode identified in v2 n=300 wrong autopsy (5/8 = 62% wrong).

    Designed for use with snapshots enriched by _enrich_snap() (adds a `trend`
    block with pct_chg_14d, pct_chg_30d, dist_from_14d_high_pct,
    dist_from_14d_low_pct). Falls back gracefully when `trend` is missing.
    """
    hours = decider_mod._HORIZON_TO_HOURS.get(horizon, 24)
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
        "Empirical basis (v2 n=300 wrong autopsy): rsi_overbought shorts had 5/8 "
        "= 62% wrong rate; the wrongs were the ones still pinned near 14d highs "
        "(squeeze territory), not the ones with room to fall.\n"
        "     b. 30D CAPITULATION VETO: if SHORT and pct_chg_30d <= -25% "
        "(price already crashed >=25% in 30d), force NEUTRAL — this is "
        "capitulation, not normal mean-reversion. Empirical basis: ETH "
        "2026-02-05 short was the single worst v2 trade (-14.41% squeeze); "
        "pct_chg_30d there was -44.59% while the 3 successful preceding ETH "
        "shorts (Jan 29 / Jan 30 / Feb 01) had pct_chg_30d of -5.85% / -8.91% "
        "/ -19.09% — i.e., trend was still extending. Crash-then-bounce setups "
        "are NOT the same as mid-trend mean-reversion.\n"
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


_PROMPT_FNS = {"v1": _PROMPT_V1, "v2": _prompt_v2, "v3": _prompt_v3}


# Bars of history to inspect for trend metrics. 4h cadence:
#   14d = 84 bars, 30d = 180 bars.
_TREND_BARS_14D = 84
_TREND_BARS_30D = 180


def _enrich_snap(snap, history_by_sym):
    """Add a `trend` block to a snapshot from prior backfill history.

    history_by_sym: dict[sym] -> list of snapshots sorted ascending by ts,
                    including the current snap itself. We look STRICTLY BEFORE
                    the current ts so the metric never peeks at the future.
    """
    sym = snap.get("symbol")
    ts = snap.get("ts")
    rows = history_by_sym.get(sym) or []
    px_now = _entry_price(snap)
    if px_now is None or not rows:
        return snap
    # find index of current snap (or first ts > current = end)
    cur_idx = None
    for i, r in enumerate(rows):
        if r.get("ts") == ts:
            cur_idx = i
            break
    if cur_idx is None:
        return snap
    look14 = max(0, cur_idx - _TREND_BARS_14D)
    look30 = max(0, cur_idx - _TREND_BARS_30D)
    win14 = rows[look14:cur_idx]
    win30 = rows[look30:cur_idx]
    p14 = [px for px in (_entry_price(r) for r in win14) if px is not None]
    p30 = [px for px in (_entry_price(r) for r in win30) if px is not None]
    trend = {}
    if p14:
        ref_14d = p14[0]
        max_14d = max(p14 + [px_now])
        min_14d = min(p14 + [px_now])
        trend["pct_chg_14d"] = round((px_now - ref_14d) / ref_14d * 100, 2)
        trend["dist_from_14d_high_pct"] = round((px_now - max_14d) / max_14d * 100, 2)
        trend["dist_from_14d_low_pct"] = round((px_now - min_14d) / min_14d * 100, 2)
    if p30:
        ref_30d = p30[0]
        trend["pct_chg_30d"] = round((px_now - ref_30d) / ref_30d * 100, 2)
    if not trend:
        return snap
    enriched = dict(snap)
    enriched["trend"] = trend
    return enriched


def _iter_jsonl(path):
    with open(path, "r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            yield json.loads(line)


def _stride(rows, k):
    n = len(rows)
    if n == 0 or k <= 0:
        return []
    idx = [round(i * (n - 1) / (k - 1)) if k > 1 else 0 for i in range(k)]
    return [rows[i] for i in idx]


def _build_messages(symbol, snap, horizon, prompt_fn):
    payload = {
        "symbol": symbol,
        "horizon": horizon,
        "snapshot": snap,
        "recent_lessons": "(no prior lessons yet)",
    }
    return [
        {"role": "system", "content": prompt_fn(horizon)},
        {"role": "user",
         "content": json.dumps(payload, ensure_ascii=False, default=str)},
    ]


def _entry_price(snap):
    spot = snap.get("spot") or {}
    fapi = snap.get("fapi") or {}
    p = spot.get("price") if spot.get("price") is not None else fapi.get("price")
    return float(p) if p is not None else None


def _exit_price(snaps_sorted, symbol, entry_ts_iso, horizon_h):
    entry_dt = datetime.fromisoformat(entry_ts_iso.replace("Z", "+00:00"))
    from datetime import timedelta
    threshold = entry_dt + timedelta(hours=horizon_h)
    for s in snaps_sorted:
        if s.get("symbol") != symbol:
            continue
        try:
            ts = datetime.fromisoformat(s["ts"].replace("Z", "+00:00"))
        except (KeyError, ValueError):
            continue
        if ts >= threshold:
            return _entry_price(s)
    return None


def _run(model, prompt_key, n_per_symbol=30, delay_s=0.6):
    prompt_fn = _PROMPT_FNS[prompt_key]
    all_snaps = list(_iter_jsonl(_SNAPSHOTS))
    all_sorted = sorted(all_snaps, key=lambda s: s.get("ts", ""))

    # Per-symbol history for trend enrichment — only okx_backfill rows.
    history_by_sym = {}
    for sym in ("BTC", "ETH"):
        rows = [s for s in all_snaps
                if s.get("symbol") == sym and s.get("source") == "okx_backfill"]
        rows.sort(key=lambda s: s["ts"])
        history_by_sym[sym] = rows

    samples = []
    for sym in ("BTC", "ETH"):
        rows = list(history_by_sym[sym])
        rows = rows[:-_TRAIL_BARS] if len(rows) > _TRAIL_BARS else rows
        samples.extend(_stride(rows, n_per_symbol))

    print(f"[calib] model={model} prompt={prompt_key} "
          f"samples={len(samples)} ({n_per_symbol} per symbol)")

    enrich = prompt_key == "v3"
    results = []
    for i, raw_snap in enumerate(samples, 1):
        snap = _enrich_snap(raw_snap, history_by_sym) if enrich else raw_snap
        sym = snap["symbol"]
        ts = snap["ts"]
        msgs = _build_messages(sym, snap, _HORIZON, prompt_fn)
        t0 = time.time()
        content = None
        last_err = None
        backoff = delay_s
        for attempt in range(6):
            try:
                content = decider_mod._chat(model, msgs)
                break
            except Exception as e:
                last_err = e
                msg = str(e)
                if "429" in msg or "Too Many Requests" in msg:
                    print(f"[calib] {i}/{len(samples)} {sym}@{ts} 429, "
                          f"sleeping {backoff:.1f}s (attempt {attempt+1}/6)")
                    time.sleep(backoff)
                    backoff = min(backoff * 1.8 + 4, 60)
                    continue
                break
        if content is None:
            print(f"[calib] {i}/{len(samples)} {sym}@{ts} gave up: {last_err}")
            results.append({"symbol": sym, "ts": ts, "error": str(last_err)})
            time.sleep(delay_s)
            continue
        parsed = decider_mod._parse(content)
        latency_ms = int((time.time() - t0) * 1000)
        if not parsed:
            print(f"[calib] {i}/{len(samples)} {sym}@{ts} unparseable: "
                  f"{content[:120]!r}")
            results.append({"symbol": sym, "ts": ts, "error": "unparseable",
                            "raw": content[:500]})
            time.sleep(delay_s)
            continue

        direction = parsed.get("direction")
        target = parsed.get("target")
        if target is not None:
            try:
                target = float(target)
            except (TypeError, ValueError):
                target = None
        entry = _entry_price(snap)
        row = {
            "symbol": sym,
            "ts": ts,
            "direction": direction,
            "target": target,
            "entry": entry,
            "reasoning": (parsed.get("reasoning") or "")[:400],
            "tags": parsed.get("tags") or [],
            "latency_ms": latency_ms,
        }

        if direction in ("long", "short") and entry is not None:
            exit_px = _exit_price(all_sorted, sym, ts, _HORIZON_H)
            if exit_px is None:
                row["verdict"] = "no_exit_data"
                row["pnl_pct"] = None
            else:
                verdict, pnl = rev_mod._classify(direction, entry,
                                                 float(exit_px), target)
                row["exit"] = float(exit_px)
                row["verdict"] = verdict
                row["pnl_pct"] = round(pnl, 4)
        else:
            row["verdict"] = "neutral"
            row["pnl_pct"] = None
        results.append(row)
        print(f"[calib] {i}/{len(samples)} {sym}@{ts} -> "
              f"{row.get('direction','?'):>7} "
              f"verdict={row.get('verdict','?')} "
              f"pnl={row.get('pnl_pct')}")
        time.sleep(delay_s)

    correct = sum(1 for r in results if r.get("verdict") == "correct")
    wrong = sum(1 for r in results if r.get("verdict") == "wrong")
    no_move = sum(1 for r in results if r.get("verdict") == "no-move")
    neutral = sum(1 for r in results if r.get("verdict") == "neutral")
    errors = sum(1 for r in results if r.get("error"))
    n_sig = correct + wrong + no_move
    pnl_sum = sum((r.get("pnl_pct") or 0) *
                  (1 if r.get("direction") == "long" else -1)
                  for r in results if r.get("verdict") in ("correct", "wrong", "no-move"))

    summary = {
        "model": model,
        "prompt_key": prompt_key,
        "horizon": _HORIZON,
        "n_samples": len(samples),
        "n_signals": n_sig,
        "neutral": neutral,
        "errors": errors,
        "correct": correct,
        "wrong": wrong,
        "no_move": no_move,
        "hit_rate": round(correct / n_sig, 4) if n_sig else 0.0,
        "pnl_sum_pct": round(pnl_sum, 4),
        "ran_at": datetime.now(timezone.utc).isoformat(timespec="seconds")
                   .replace("+00:00", "Z"),
    }
    per_sym = {}
    for sym in ("BTC", "ETH"):
        rs = [r for r in results if r["symbol"] == sym]
        c = sum(1 for r in rs if r.get("verdict") == "correct")
        w = sum(1 for r in rs if r.get("verdict") == "wrong")
        nm = sum(1 for r in rs if r.get("verdict") == "no-move")
        ntr = sum(1 for r in rs if r.get("verdict") == "neutral")
        sig = c + w + nm
        p = sum((r.get("pnl_pct") or 0) *
                (1 if r.get("direction") == "long" else -1)
                for r in rs if r.get("verdict") in ("correct", "wrong", "no-move"))
        per_sym[sym] = {
            "n_signals": sig, "neutral": ntr,
            "correct": c, "wrong": w, "no_move": nm,
            "hit_rate": round(c / sig, 4) if sig else 0.0,
            "pnl_sum_pct": round(p, 4),
        }
    summary["per_symbol"] = per_sym

    os.makedirs(_OUT_DIR, exist_ok=True)
    stamp = summary["ran_at"].replace(":", "").replace("-", "")
    out_path = os.path.join(_OUT_DIR,
                            f"prompt_calib_{prompt_key}_{model}_{stamp}.json")
    blob = {"summary": summary, "results": results}
    with open(out_path, "w", encoding="utf-8") as fh:
        json.dump(blob, fh, ensure_ascii=False, indent=2)
    print(f"[calib] wrote {out_path}")
    print(f"[calib] summary: {json.dumps(summary, indent=2)}")
    return out_path, summary


def _report(v1_path, v2_path):
    with open(v1_path) as f:
        v1 = json.load(f)["summary"]
    with open(v2_path) as f:
        v2 = json.load(f)["summary"]
    print("\n=== prompt v1 vs v2 ({}) ===".format(v1["model"]))
    cols = ["scope", "n_sig", "neutral", "hit", "pnl_sum%"]
    rows = []
    for v, label in ((v1, "v1"), (v2, "v2")):
        rows.append((f"{label}/ALL", v["n_signals"], v["neutral"],
                     v["hit_rate"], v["pnl_sum_pct"]))
        for sym in ("BTC", "ETH"):
            ps = v["per_symbol"][sym]
            rows.append((f"{label}/{sym}", ps["n_signals"], ps["neutral"],
                         ps["hit_rate"], ps["pnl_sum_pct"]))
    print(f"{cols[0]:<10}{cols[1]:<7}{cols[2]:<9}{cols[3]:<8}{cols[4]:<10}")
    print("-" * 50)
    for r in rows:
        print(f"{r[0]:<10}{r[1]:<7}{r[2]:<9}{r[3]:<8}{r[4]:<10}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="gemini-2.5-flash")
    ap.add_argument("--prompt", choices=["v1", "v2", "v3"], default="v1")
    ap.add_argument("--n-per-symbol", type=int, default=30)
    ap.add_argument("--delay-s", type=float, default=0.6)
    ap.add_argument("--report", nargs=2, metavar=("V1_PATH", "V2_PATH"),
                    help="Compare two run files instead of running")
    args = ap.parse_args()

    if args.report:
        _report(*args.report)
        return
    _run(args.model, args.prompt, args.n_per_symbol, args.delay_s)


if __name__ == "__main__":
    main()
