"""Entry point: python -m decision_ledger {record|review|reflect|snapshot|recall} ..."""
from __future__ import annotations

import argparse
import json
import sys

from ..core import (
    backfill,
    backtest,
    recaller,
    recorder,
    reflector,
    reviewer,
    snapshot_log,
    vector_store,
)
from .. import decider


def _cmd_record(args) -> int:
    rec = recorder.record(
        symbol=args.symbol,
        direction=args.direction,
        target=args.target,
        horizon=args.horizon,
        reasoning=args.reasoning,
    )
    print(json.dumps(rec, ensure_ascii=False, indent=2))
    return 0


def _cmd_review(args) -> int:
    outcomes = reviewer.run(force=args.force, decision_id=args.id)
    print(json.dumps(outcomes, ensure_ascii=False, indent=2))
    return 0


def _cmd_reflect(args) -> int:
    lessons = reflector.run(also_correct=args.also_correct)
    print(json.dumps(lessons, ensure_ascii=False, indent=2))
    return 0


def _cmd_snapshot(args) -> int:
    snap = snapshot_log.append(args.symbol)
    print(json.dumps(snap, ensure_ascii=False, indent=2))
    return 0


def _cmd_recall(args) -> int:
    results = recaller.recall(
        symbol=args.symbol,
        direction=args.direction,
        rsi=args.rsi,
        fear_greed=args.fg,
        funding=args.funding,
        long_short_ratio=args.ls_ratio,
        k=args.k,
        agent_id=args.agent_id,
    )
    print(json.dumps(results, ensure_ascii=False, indent=2))
    return 0


def _cmd_vector(args) -> int:
    if args.op == "rebuild":
        n = vector_store.rebuild_from_jsonl()
        print(json.dumps({"rebuilt": n}, ensure_ascii=False, indent=2))
        return 0
    if args.op == "stats":
        print(json.dumps(vector_store.stats(), ensure_ascii=False, indent=2))
        return 0
    if args.op == "search":
        if not args.query:
            print("--query required for vector search", file=sys.stderr)
            return 2
        hits = vector_store.search(
            query_text=args.query,
            symbol=args.symbol,
            agent_id=args.agent_id,
            k=args.k,
        )
        print(json.dumps(hits, ensure_ascii=False, indent=2))
        return 0
    print(f"unknown vector op: {args.op}", file=sys.stderr)
    return 2


def _cmd_backtest(args) -> int:
    if args.mode == "replay":
        result = backtest.replay_decisions(
            symbol=args.symbol,
            horizon=args.horizon,
            agent_id=args.agent_id,
        )
    else:
        if not args.symbol:
            print("--symbol required for strategy backtest", file=sys.stderr)
            return 2
        result = backtest.backtest_strategy(
            symbol=args.symbol,
            horizon=args.horizon or "24h",
        )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def _cmd_backfill(args) -> int:
    results = backfill.backfill(
        symbols=tuple(args.symbols),
        days=args.days,
        interval=args.interval,
    )
    print(json.dumps(results, ensure_ascii=False, indent=2))
    return 0


def _cmd_decide(args) -> int:
    horizons = args.horizons if args.horizons else [args.horizon]
    if args.all_models:
        records = decider.decide_all(args.symbol, horizons=horizons)
    else:
        if not args.model:
            print("--model required unless --all-models is set", file=sys.stderr)
            return 2
        records = []
        for h in horizons:
            rec = decider.decide_one(args.symbol, args.model, horizon=h)
            if rec is not None:
                records.append(rec)
    print(json.dumps(records, ensure_ascii=False, indent=2))
    return 0 if records else 1


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="decision_ledger")
    sub = p.add_subparsers(dest="cmd", required=True)

    pr = sub.add_parser("record", help="Capture a decision snapshot")
    pr.add_argument("--symbol", required=True, choices=["BTC", "ETH"])
    pr.add_argument("--direction", required=True,
                    choices=["long", "short", "neutral"])
    pr.add_argument("--target", type=float, default=None)
    pr.add_argument("--horizon", choices=["30m", "4h", "24h", "72h", "7d"], default="24h")
    pr.add_argument("--reasoning", default="")
    pr.set_defaults(func=_cmd_record)

    pv = sub.add_parser("review", help="Classify pending decisions past horizon")
    pv.add_argument("--id", default=None,
                    help="Only review this decision id")
    pv.add_argument("--force", action="store_true",
                    help="Review even if horizon has not elapsed")
    pv.set_defaults(func=_cmd_review)

    pf = sub.add_parser("reflect", help="Generate lessons from wrong outcomes")
    pf.add_argument("--also-correct", action="store_true",
                    help="Also generate lessons from correct outcomes")
    pf.set_defaults(func=_cmd_reflect)

    ps = sub.add_parser("snapshot",
                        help="Append a passive market snapshot (no decision)")
    ps.add_argument("--symbol", required=True, choices=["BTC", "ETH"])
    ps.set_defaults(func=_cmd_snapshot)

    pc = sub.add_parser("recall", help="Recall top-k similar lessons by tag overlap")
    pc.add_argument("--symbol", required=True, choices=["BTC", "ETH"])
    pc.add_argument("--direction", choices=["long", "short", "neutral"],
                    default=None)
    pc.add_argument("--rsi", type=float, default=None,
                    help="Current RSI for zone tagging")
    pc.add_argument("--fg", type=int, default=None,
                    help="Current Fear & Greed value (0-100)")
    pc.add_argument("--funding", type=float, default=None,
                    help="Current funding rate (e.g. 0.0001)")
    pc.add_argument("--ls-ratio", type=float, default=None,
                    help="Current long/short ratio")
    pc.add_argument("-k", type=int, default=5)
    pc.add_argument("--agent-id", default=None,
                    help="Filter lessons to those emitted by this agent")
    pc.set_defaults(func=_cmd_recall)

    pb = sub.add_parser("backtest",
                        help="Replay decisions or run a baseline strategy on snapshots.jsonl")
    pb.add_argument("--mode", choices=["replay", "strategy"], default="replay",
                    help="replay = score past decisions; strategy = test baseline rule")
    pb.add_argument("--symbol", choices=["BTC", "ETH"], default=None)
    pb.add_argument("--horizon", choices=["30m", "4h", "24h", "72h", "7d"],
                    default=None)
    pb.add_argument("--agent-id", default=None,
                    help="Filter decisions to those emitted by this agent")
    pb.set_defaults(func=_cmd_backtest)

    pvec = sub.add_parser("vector",
                          help="Phase 3 vector recall: build / search the lesson index")
    pvec.add_argument("op", choices=["rebuild", "stats", "search"])
    pvec.add_argument("--query", default=None,
                      help="Free text query for vector search")
    pvec.add_argument("--symbol", choices=["BTC", "ETH"], default=None)
    pvec.add_argument("--agent-id", default=None)
    pvec.add_argument("-k", type=int, default=5)
    pvec.set_defaults(func=_cmd_vector)

    pbf = sub.add_parser("backfill",
                         help="Pull Binance fapi history (OHLC+funding+OI+L/S) into data/snapshots.jsonl")
    pbf.add_argument("--symbols", nargs="+", default=["BTC", "ETH"],
                     choices=["BTC", "ETH"])
    pbf.add_argument("--days", type=int, default=180)
    pbf.add_argument("--interval", choices=["1h", "4h", "1d"], default="4h")
    pbf.set_defaults(func=_cmd_backfill)

    pd = sub.add_parser("decide", help="Ask LLM(s) to propose a decision")
    pd.add_argument("--symbol", required=True, choices=["BTC", "ETH"])
    pd.add_argument("--model", default=None,
                    help="Single model id (see decider.MODELS)")
    pd.add_argument("--all-models", action="store_true",
                    help="Fan-out: one decision per registered model")
    pd.add_argument("--horizon", choices=["4h", "24h", "72h"], default="24h",
                    help="Single horizon for this decision (default 24h)")
    pd.add_argument("--horizons", nargs="+", choices=["4h", "24h", "72h"],
                    default=None,
                    help="Fan-out over multiple horizons (overrides --horizon)")
    pd.set_defaults(func=_cmd_decide)

    args = p.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
