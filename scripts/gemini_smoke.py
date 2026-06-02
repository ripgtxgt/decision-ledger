#!/usr/bin/env python3
"""Gemini smoke test — verify decider._route + Google OpenAI-compat endpoint.

Sends a trivial chat completion and prints model + first 200 chars of reply.
Independent of Coinglass — only needs GOOGLE_API_KEY in secrets/decision-ledger.env.
"""
from __future__ import annotations

import pathlib
import sys

_HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(_HERE.parent / "src"))

from decision_ledger import _secrets  # noqa: E402
from decision_ledger import decider  # noqa: E402

_secrets.load()

MODEL = sys.argv[1] if len(sys.argv) > 1 else "gemini-3.1-pro-preview"

messages = [
    {"role": "system",
     "content": "Reply with one JSON object: "
                "{\"ok\": true, \"model\": \"<self-name>\", \"motto\": \"<one-line>\"}. "
                "No markdown fences, no prose."},
    {"role": "user", "content": "ping"},
]

import urllib.error  # noqa: E402

try:
    out = decider._chat(MODEL, messages)
except urllib.error.HTTPError as e:
    body = ""
    try:
        body = e.read().decode("utf-8", errors="replace")
    except Exception:
        pass
    print(f"FAIL model={MODEL} HTTP={e.code} body={body[:600]!r}")
    sys.exit(1)
except Exception as e:
    print(f"FAIL model={MODEL} err={e!r}")
    sys.exit(1)

snippet = (out or "").strip().replace("\n", " ")
if len(snippet) > 240:
    snippet = snippet[:237] + "..."
print(f"OK model={MODEL}")
print(f"reply: {snippet}")

parsed = decider._parse(out)
print(f"parsed: {parsed}")
