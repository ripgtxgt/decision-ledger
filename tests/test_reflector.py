"""Reflector tests: wrong outcome -> tagged lesson, idempotent re-runs."""
import json
import os
import tempfile
import unittest
from unittest import mock

from decision_ledger.core import reflector


def _make_dec(id_, direction="long", symbol="BTC",
              rsi=72.0, ls=1.8, funding=0.0005, fg_value=75):
    return {
        "id": id_,
        "created_at": "2026-05-18T07:00:00Z",
        "symbol": symbol,
        "direction": direction,
        "target": 110000.0,
        "horizon": "24h",
        "reasoning": "fixture",
        "snapshot": {
            "ts": "2026-05-18T07:46:00Z",
            "symbol": symbol,
            "spot": {"price": 100000.0, "rsi": rsi, "adx": 22.0,
                     "vol_ratio": 1.1, "ob_imbalance": 0.05},
            "fapi": {"price": 100050.0, "rsi": rsi + 1, "adx": 23.0,
                     "vol_ratio": 1.2, "ob_imbalance": 0.06,
                     "funding": funding, "oi_change_1h": 0.01,
                     "long_short_ratio": ls, "taker_buy_sell": 1.05},
            "basis": -50.0,
            "fear_greed": {"value": fg_value, "classification": "Greed",
                           "ts": 1747555200},
            "bviv": None, "polymarket_signal": None, "macro_phase": None,
            "smart_money": {"long_short_ratio": ls, "taker_buy_sell": 1.05,
                            "source": "binance_fapi(top-account)"},
            "errors": {},
        },
        "status": "wrong",
    }


def _make_outcome(dec_id, verdict="wrong", pnl=-8.0):
    return {
        "decision_id": dec_id,
        "reviewed_at": "2026-05-19T07:00:00Z",
        "symbol": "BTC",
        "direction": "long",
        "entry_price": 100000.0,
        "exit_price": 92000.0,
        "target": 110000.0,
        "pnl_pct": pnl,
        "verdict": verdict,
        "horizon": "24h",
        "forced": False,
    }


class ReflectorTests(unittest.TestCase):
    def _wire(self, decs, outs):
        self.tmp_ctx = tempfile.TemporaryDirectory()
        tmp = self.tmp_ctx.name
        dec_path = os.path.join(tmp, "decisions.jsonl")
        out_path = os.path.join(tmp, "outcomes.jsonl")
        les_path = os.path.join(tmp, "lessons.jsonl")
        idx_path = os.path.join(tmp, "index.json")
        with open(dec_path, "w", encoding="utf-8") as fh:
            for d in decs:
                fh.write(json.dumps(d) + "\n")
        with open(out_path, "w", encoding="utf-8") as fh:
            for o in outs:
                fh.write(json.dumps(o) + "\n")
        patches = [
            mock.patch.object(reflector, "_DATA_DIR", tmp),
            mock.patch.object(reflector, "_DECISIONS", dec_path),
            mock.patch.object(reflector, "_OUTCOMES", out_path),
            mock.patch.object(reflector, "_LESSONS", les_path),
            mock.patch.object(reflector, "_INDEX", idx_path),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        return tmp, dec_path, out_path, les_path, idx_path

    def tearDown(self):
        if hasattr(self, "tmp_ctx"):
            self.tmp_ctx.cleanup()

    def test_wrong_outcome_creates_tagged_lesson(self):
        dec = _make_dec("dec_001", direction="long", rsi=72.0,
                        ls=1.8, funding=0.0005, fg_value=80)
        out = _make_outcome("dec_001", verdict="wrong", pnl=-8.0)
        tmp, _, _, les_path, idx_path = self._wire([dec], [out])

        lessons = reflector.run()
        self.assertEqual(len(lessons), 1)
        lesson = lessons[0]
        self.assertEqual(lesson["decision_id"], "dec_001")
        self.assertEqual(lesson["verdict"], "wrong")
        tags = set(lesson["tags"])
        self.assertIn("coin_BTC", tags)
        self.assertIn("direction_long", tags)
        self.assertIn("verdict_wrong", tags)
        self.assertIn("rsi_overbought", tags)
        self.assertIn("fg_extreme_greed", tags)
        self.assertIn("fail_crowded_long_at_entry", tags)
        self.assertIn("fail_high_positive_funding_at_long_entry", tags)
        self.assertIn("fail_long_into_overbought", tags)
        self.assertIn("fail_large_adverse_move", tags)

        # lessons.jsonl written
        with open(les_path, "r", encoding="utf-8") as fh:
            stored = [json.loads(l) for l in fh if l.strip()]
        self.assertEqual(len(stored), 1)

        # index.json has tag map + reflected list
        with open(idx_path, "r", encoding="utf-8") as fh:
            idx = json.load(fh)
        self.assertIn("dec_001", idx["reflected_outcomes"])
        self.assertIn(lesson["id"], idx["tag_to_lessons"]["coin_BTC"])

    def test_idempotent_rerun(self):
        dec = _make_dec("dec_002")
        out = _make_outcome("dec_002", verdict="wrong", pnl=-8.0)
        self._wire([dec], [out])

        first = reflector.run()
        second = reflector.run()
        self.assertEqual(len(first), 1)
        self.assertEqual(len(second), 0)

    def test_correct_skipped_by_default(self):
        dec = _make_dec("dec_003")
        out = _make_outcome("dec_003", verdict="correct", pnl=10.0)
        self._wire([dec], [out])
        self.assertEqual(reflector.run(), [])

    def test_also_correct_flag_includes_correct(self):
        dec = _make_dec("dec_004")
        out = _make_outcome("dec_004", verdict="correct", pnl=10.0)
        self._wire([dec], [out])
        lessons = reflector.run(also_correct=True)
        self.assertEqual(len(lessons), 1)
        self.assertEqual(lessons[0]["verdict"], "correct")

    def test_no_move_skipped(self):
        dec = _make_dec("dec_005")
        out = _make_outcome("dec_005", verdict="no-move", pnl=0.1)
        self._wire([dec], [out])
        self.assertEqual(reflector.run(), [])


if __name__ == "__main__":
    unittest.main()
