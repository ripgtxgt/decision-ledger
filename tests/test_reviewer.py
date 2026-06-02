"""Reviewer tests with injected snapshots + price provider (no network)."""
import json
import os
import tempfile
import unittest
from unittest import mock

from decision_ledger.core import reviewer


def _make_snap(price, **overrides):
    snap = {
        "ts": "2026-05-18T07:46:00Z",
        "symbol": "BTC",
        "spot": {"price": price, "rsi": 55.0, "adx": 22.0,
                 "vol_ratio": 1.1, "ob_imbalance": 0.05},
        "fapi": {"price": price + 50, "rsi": 56.0, "adx": 23.0,
                 "vol_ratio": 1.2, "ob_imbalance": 0.06,
                 "funding": 0.0001, "oi_change_1h": 0.01,
                 "long_short_ratio": 1.1, "taker_buy_sell": 1.05},
        "basis": -50.0,
        "fear_greed": {"value": 60, "classification": "Greed", "ts": 1747555200},
        "bviv": None, "polymarket_signal": None, "macro_phase": None,
        "smart_money": {"long_short_ratio": 1.1, "taker_buy_sell": 1.05,
                        "source": "binance_fapi(top-account)"},
        "errors": {},
    }
    snap.update(overrides)
    return snap


def _make_dec(id_="dec_test_001", direction="long", target=110000.0,
              horizon="24h", entry=100000.0,
              created_at="2026-05-18T07:00:00Z", status="pending"):
    return {
        "id": id_,
        "created_at": created_at,
        "symbol": "BTC",
        "direction": direction,
        "target": target,
        "horizon": horizon,
        "reasoning": "fixture",
        "snapshot": _make_snap(entry),
        "status": status,
    }


class ReviewerTests(unittest.TestCase):
    def _setup_tmp(self, decisions):
        self.tmp_ctx = tempfile.TemporaryDirectory()
        tmp = self.tmp_ctx.name
        dec_path = os.path.join(tmp, "decisions.jsonl")
        out_path = os.path.join(tmp, "outcomes.jsonl")
        with open(dec_path, "w", encoding="utf-8") as fh:
            for d in decisions:
                fh.write(json.dumps(d) + "\n")
        return tmp, dec_path, out_path

    def tearDown(self):
        if hasattr(self, "tmp_ctx"):
            self.tmp_ctx.cleanup()

    def test_missing_file_returns_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(reviewer, "_DATA_DIR", tmp), \
                 mock.patch.object(reviewer, "_DECISIONS",
                                   os.path.join(tmp, "decisions.jsonl")), \
                 mock.patch.object(reviewer, "_OUTCOMES",
                                   os.path.join(tmp, "outcomes.jsonl")):
                self.assertEqual(reviewer.run(force=True), [])

    def test_horizon_not_elapsed_no_force_skips(self):
        future = "2099-01-01T00:00:00Z"
        dec = _make_dec(created_at=future)
        tmp, dec_path, out_path = self._setup_tmp([dec])
        with mock.patch.object(reviewer, "_DATA_DIR", tmp), \
             mock.patch.object(reviewer, "_DECISIONS", dec_path), \
             mock.patch.object(reviewer, "_OUTCOMES", out_path):
            outs = reviewer.run(force=False,
                                price_provider=lambda s: 105000.0)
            self.assertEqual(outs, [])

    def test_force_target_hit_marks_correct(self):
        dec = _make_dec(direction="long", target=110000.0, entry=100000.0)
        tmp, dec_path, out_path = self._setup_tmp([dec])
        with mock.patch.object(reviewer, "_DATA_DIR", tmp), \
             mock.patch.object(reviewer, "_DECISIONS", dec_path), \
             mock.patch.object(reviewer, "_OUTCOMES", out_path):
            outs = reviewer.run(force=True,
                                price_provider=lambda s: 111000.0)
            self.assertEqual(len(outs), 1)
            self.assertEqual(outs[0]["verdict"], "correct")
            self.assertEqual(outs[0]["entry_price"], 100000.0)
            self.assertEqual(outs[0]["exit_price"], 111000.0)
            # decision file rewritten with new status
            with open(dec_path, "r", encoding="utf-8") as fh:
                refreshed = [json.loads(l) for l in fh if l.strip()]
            self.assertEqual(refreshed[0]["status"], "correct")
            # outcome appended
            with open(out_path, "r", encoding="utf-8") as fh:
                outcomes = [json.loads(l) for l in fh if l.strip()]
            self.assertEqual(len(outcomes), 1)
            self.assertEqual(outcomes[0]["verdict"], "correct")

    def test_force_wrong_direction_marks_wrong(self):
        dec = _make_dec(direction="long", target=110000.0, entry=100000.0)
        tmp, dec_path, out_path = self._setup_tmp([dec])
        with mock.patch.object(reviewer, "_DATA_DIR", tmp), \
             mock.patch.object(reviewer, "_DECISIONS", dec_path), \
             mock.patch.object(reviewer, "_OUTCOMES", out_path):
            outs = reviewer.run(force=True,
                                price_provider=lambda s: 95000.0)
            self.assertEqual(outs[0]["verdict"], "wrong")
            self.assertAlmostEqual(outs[0]["pnl_pct"], -5.0, places=4)

    def test_force_small_move_marks_no_move(self):
        dec = _make_dec(direction="long", target=110000.0, entry=100000.0)
        tmp, dec_path, out_path = self._setup_tmp([dec])
        with mock.patch.object(reviewer, "_DATA_DIR", tmp), \
             mock.patch.object(reviewer, "_DECISIONS", dec_path), \
             mock.patch.object(reviewer, "_OUTCOMES", out_path):
            outs = reviewer.run(force=True,
                                price_provider=lambda s: 100200.0)
            self.assertEqual(outs[0]["verdict"], "no-move")

    def test_id_filter_processes_only_target(self):
        a = _make_dec(id_="dec_AAA", entry=100000.0)
        b = _make_dec(id_="dec_BBB", entry=100000.0)
        tmp, dec_path, out_path = self._setup_tmp([a, b])
        with mock.patch.object(reviewer, "_DATA_DIR", tmp), \
             mock.patch.object(reviewer, "_DECISIONS", dec_path), \
             mock.patch.object(reviewer, "_OUTCOMES", out_path):
            outs = reviewer.run(force=True, decision_id="dec_AAA",
                                price_provider=lambda s: 111000.0)
            self.assertEqual(len(outs), 1)
            self.assertEqual(outs[0]["decision_id"], "dec_AAA")
            # B is still pending
            with open(dec_path, "r", encoding="utf-8") as fh:
                refreshed = {json.loads(l)["id"]: json.loads(l)
                             for l in fh if l.strip()}
            self.assertEqual(refreshed["dec_BBB"]["status"], "pending")
            self.assertEqual(refreshed["dec_AAA"]["status"], "correct")

    def test_short_target_hit(self):
        dec = _make_dec(direction="short", target=95000.0, entry=100000.0)
        tmp, dec_path, out_path = self._setup_tmp([dec])
        with mock.patch.object(reviewer, "_DATA_DIR", tmp), \
             mock.patch.object(reviewer, "_DECISIONS", dec_path), \
             mock.patch.object(reviewer, "_OUTCOMES", out_path):
            outs = reviewer.run(force=True,
                                price_provider=lambda s: 94000.0)
            self.assertEqual(outs[0]["verdict"], "correct")


if __name__ == "__main__":
    unittest.main()
