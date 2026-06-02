"""Lazy loader for secrets/decision-ledger.env into os.environ.

Why this exists: the project rule is "stdlib + public endpoints + no API keys."
Coinglass (historical futures data) and Google Gemini are the first
controlled exceptions. systemd `EnvironmentFile=` already injects them when
the timer fires, but manual runs (cron, CLI, smoke tests) miss that, so
this module also reads the env file directly as a fallback.

Idempotent: load() does nothing if called twice; env-file values never
override values already present in os.environ (so systemd-injected vars
win, and CI can always override via `KEY=... python -m ...`).
"""
from __future__ import annotations

import os

_ENV_PATH = os.path.normpath(
    os.path.join(os.path.dirname(__file__), "..", "..", "secrets",
                 "decision-ledger.env")
)
_LOADED = False


def _parse_env_file(path):
    out = {}
    try:
        with open(path, "r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                if "=" not in line:
                    continue
                k, _, v = line.partition("=")
                k = k.strip()
                v = v.strip()
                if len(v) >= 2 and v[0] == v[-1] and v[0] in ("'", '"'):
                    v = v[1:-1]
                if k:
                    out[k] = v
    except FileNotFoundError:
        pass
    return out


def load(path=None, force=False):
    """Read the env file once and inject missing keys into os.environ.

    Already-set env vars are preserved (systemd-injected > file-injected).
    Use force=True only for tests that need to re-read.
    """
    global _LOADED
    if _LOADED and not force:
        return
    target = path or _ENV_PATH
    for k, v in _parse_env_file(target).items():
        os.environ.setdefault(k, v)
    _LOADED = True


def require(name):
    """Return env var `name`, triggering load() first. Raises if still missing."""
    load()
    val = os.environ.get(name)
    if not val:
        raise RuntimeError(
            "missing required secret " + repr(name) + "; expected in env or "
            + _ENV_PATH
        )
    return val
