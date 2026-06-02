"""Smoke test: ask gemini-2.5-flash for a BTC/24h decision via decider._route."""
import json
import sys

sys.path.insert(
    0, "/home/ubuntu/.openclaw/workspace/projects/decision-ledger/src"
)

from decision_ledger import decider  # noqa: E402

rec = decider.decide_one("BTC", "gemini-2.5-flash", horizon="24h")
if rec:
    print(json.dumps(rec, ensure_ascii=False, indent=2))
else:
    print("NONE returned")
    sys.exit(1)
