"""Alternative.me Crypto Fear & Greed adapter (free, public, no key)."""
from __future__ import annotations

import json
import urllib.request

API = "https://api.alternative.me/fng/"
_TIMEOUT = 10


def snapshot() -> dict:
    """Return {value, classification, ts}.

    `value` is 0-100, `classification` is e.g. 'Extreme Fear' / 'Greed'.
    """
    with urllib.request.urlopen(API, timeout=_TIMEOUT) as resp:
        payload = json.loads(resp.read().decode())
    entry = payload["data"][0]
    return {
        "value": int(entry["value"]),
        "classification": entry["value_classification"],
        "ts": int(entry["timestamp"]),
    }
