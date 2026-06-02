"""One-shot smoke inspector for data/snapshots.jsonl after a backfill run."""
import json
import pathlib

p = pathlib.Path(
    "/home/ubuntu/.openclaw/workspace/projects/decision-ledger/data/snapshots.jsonl"
)
lines = p.read_text().strip().split("\n")
print("rows:", len(lines))
first = json.loads(lines[0])
last = json.loads(lines[-1])
print("FIRST:", json.dumps(first, ensure_ascii=False))
print("LAST :", json.dumps(last, ensure_ascii=False))
parsed = [json.loads(ln) for ln in lines]
for key in ("funding", "oi_change_1h", "long_short_ratio"):
    cnt = sum(1 for r in parsed if r["fapi"].get(key) is not None)
    print(f"{key} coverage: {cnt}/{len(parsed)}")
rsi_cnt = sum(1 for r in parsed if r["spot"].get("rsi") is not None)
print(f"rsi coverage: {rsi_cnt}/{len(parsed)}")
