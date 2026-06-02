"""Backtest replay + baseline strategy harness."""
from __future__ import annotations

import unittest

from decision_ledger.core import backtest


def _snap(ts, price, rsi=55.0, funding=0.0001, symbol="BTC"):
    return {
        "ts": ts,
        "symbol": symbol,
        "spot": {"price": price, "rsi": rsi},
        "fapi": {"price": price + 10, "rsi": rsi, "funding": funding,
                 "long_short_ratio": 1.1},
        "basis": -10.0,
        "fear_greed": {"value": 50, "classification": "Neutral"},
        "smart_money": {}, "errors": {},
    }


def _dec(id_, ts, direction, entry, target, horizon="24h",
         agent_id="opus-4-7", symbol="BTC"):
    return {
        "id": id_,
        "created_at": ts,
        "symbol": symbol,
        "direction": direction,
        "target": target,
        "horizon": horizon,
        "agent_id": agent_id,
        "reasoning": "fixture",
        "snapshot": _snap(ts, entry, symbol=symbol),
        "status": "pending",
    }


class StrategyBacktestTests(unittest.TestCase):

    def test_long_signal_hits_target(self):
        snaps = [
            _snap("2026-05-15T00:00:00Z", price=100000.0, rsi=30.0,
                  funding=-0.0001),
            _snap("2026-05-16T00:00:00Z", price=102000.0, rsi=55.0),
        ]
        r = backtest.backtest_strategy("BTC", horizon="24h", snapshots=snaps)
        self.assertEqual(r["stats"]["n_signals"], 1)
        self.assertEqual(r["stats"]["correct"], 1)
        self.assertEqual(r["trades"][0]["direction"], "long")

    def test_neutral_skipped(self):
        snaps = [
            _snap("2026-05-15T00:00:00Z", price=100000.0, rsi=50.0),
            _snap("2026-05-16T00:00:00Z", price=101000.0, rsi=55.0),
        ]
        r = backtest.backtest_strategy("BTC", horizon="24h", snapshots=snaps)
        self.assertEqual(r["stats"]["n_signals"], 0)
        self.assertGreaterEqual(r["stats"]["neutral"], 1)

    def test_missing_future_snapshot_skipped(self):
        snaps = [
            _snap("2026-05-15T00:00:00Z", price=100000.0, rsi=30.0,
                  funding=-0.0001),
        ]
        r = backtest.backtest_strategy("BTC", horizon="24h", snapshots=snaps)
        self.assertEqual(r["stats"]["n_signals"], 0)


class ReplayDecisionsTests(unittest.TestCase):

    def test_leaderboard_groups_by_agent_and_horizon(self):
        snaps = [
            _snap("2026-05-15T00:00:00Z", price=100000.0),
            _snap("2026-05-16T00:00:00Z", price=104000.0),
            _snap("2026-05-18T00:00:00Z", price=98000.0),
        ]
        decisions = [
            _dec("dec_o24", "2026-05-15T00:00:00Z", "long", 100000.0, 103000.0,
                 horizon="24h", agent_id="opus-4-7"),
            _dec("dec_s24", "2026-05-15T00:00:00Z", "short", 100000.0, 99000.0,
                 horizon="24h", agent_id="sonnet-4-6"),
            _dec("dec_o72", "2026-05-15T00:00:00Z", "short", 100000.0, 98500.0,
                 horizon="72h", agent_id="opus-4-7"),
        ]
        r = backtest.replay_decisions(snapshots=snaps, decisions=decisions)
        lb = r["leaderboard"]
        by_key = {(b["agent_id"], b["horizon"]): b for b in lb}
        self.assertEqual(by_key[("opus-4-7", "24h")]["correct"], 1)
        self.assertEqual(by_key[("sonnet-4-6", "24h")]["wrong"], 1)
        self.assertEqual(by_key[("opus-4-7", "72h")]["correct"], 1)

    def test_agent_id_filter(self):
        snaps = [
            _snap("2026-05-15T00:00:00Z", price=100000.0),
            _snap("2026-05-16T00:00:00Z", price=104000.0),
        ]
        decisions = [
            _dec("dec_o", "2026-05-15T00:00:00Z", "long", 100000.0, 103000.0,
                 agent_id="opus-4-7"),
            _dec("dec_s", "2026-05-15T00:00:00Z", "long", 100000.0, 103000.0,
                 agent_id="sonnet-4-6"),
        ]
        r = backtest.replay_decisions(snapshots=snaps, decisions=decisions,
                                      agent_id="opus-4-7")
        ids = {b["agent_id"] for b in r["leaderboard"]}
        self.assertEqual(ids, {"opus-4-7"})


if __name__ == "__main__":
    unittest.main()
