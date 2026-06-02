"""End-to-end agent_id propagation: decision -> outcome -> lesson -> recall."""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from unittest import mock

from decision_ledger.core import recaller, reflector, reviewer


def _dec(id_, agent_id, direction="long", entry=100000.0,
         created_at="2026-05-18T07:00:00Z", target=110000.0,
         status="pending", symbol="BTC", horizon="24h"):
    return {
        "id": id_,
        "created_at": created_at,
        "symbol": symbol,
        "direction": direction,
        "target": target,
        "horizon": horizon,
        "agent_id": agent_id,
        "reasoning": "fixture",
        "snapshot": {
            "ts": "2026-05-18T07:00:00Z",
            "symbol": symbol,
            "spot": {"price": entry, "rsi": 55.0},
            "fapi": {"price": entry + 50, "rsi": 56.0, "funding": 0.0001,
                     "long_short_ratio": 1.1},
            "basis": -50.0,
            "fear_greed": {"value": 60, "classification": "Greed"},
            "smart_money": {}, "errors": {},
        },
        "status": status,
    }


class ReviewerAgentIdTests(unittest.TestCase):

    def test_outcome_carries_agent_id(self):
        d = _dec("dec_A", "opus-4-7", entry=100000.0)
        with tempfile.TemporaryDirectory() as tmp:
            dec_path = os.path.join(tmp, "decisions.jsonl")
            out_path = os.path.join(tmp, "outcomes.jsonl")
            with open(dec_path, "w") as fh:
                fh.write(json.dumps(d) + "\n")
            with mock.patch.object(reviewer, "_DATA_DIR", tmp), \
                 mock.patch.object(reviewer, "_DECISIONS", dec_path), \
                 mock.patch.object(reviewer, "_OUTCOMES", out_path):
                outs = reviewer.run(force=True,
                                    price_provider=lambda s: 111000.0)
        self.assertEqual(len(outs), 1)
        self.assertEqual(outs[0]["agent_id"], "opus-4-7")

    def test_outcome_agent_id_is_none_when_missing(self):
        d = _dec("dec_B", agent_id=None)
        d.pop("agent_id")
        with tempfile.TemporaryDirectory() as tmp:
            dec_path = os.path.join(tmp, "decisions.jsonl")
            out_path = os.path.join(tmp, "outcomes.jsonl")
            with open(dec_path, "w") as fh:
                fh.write(json.dumps(d) + "\n")
            with mock.patch.object(reviewer, "_DATA_DIR", tmp), \
                 mock.patch.object(reviewer, "_DECISIONS", dec_path), \
                 mock.patch.object(reviewer, "_OUTCOMES", out_path):
                outs = reviewer.run(force=True,
                                    price_provider=lambda s: 111000.0)
        self.assertIsNone(outs[0]["agent_id"])


class ReflectorAgentIdTests(unittest.TestCase):

    def _setup(self, decisions, outcomes):
        self.tmp_ctx = tempfile.TemporaryDirectory()
        tmp = self.tmp_ctx.name
        dec_path = os.path.join(tmp, "decisions.jsonl")
        out_path = os.path.join(tmp, "outcomes.jsonl")
        les_path = os.path.join(tmp, "lessons.jsonl")
        idx_path = os.path.join(tmp, "index.json")
        with open(dec_path, "w") as fh:
            for d in decisions:
                fh.write(json.dumps(d) + "\n")
        with open(out_path, "w") as fh:
            for o in outcomes:
                fh.write(json.dumps(o) + "\n")
        self._patches = [
            mock.patch.object(reflector, "_DATA_DIR", tmp),
            mock.patch.object(reflector, "_DECISIONS", dec_path),
            mock.patch.object(reflector, "_OUTCOMES", out_path),
            mock.patch.object(reflector, "_LESSONS", les_path),
            mock.patch.object(reflector, "_INDEX", idx_path),
        ]
        for p in self._patches:
            p.start()
        return les_path

    def tearDown(self):
        for p in getattr(self, "_patches", []):
            p.stop()
        if hasattr(self, "tmp_ctx"):
            self.tmp_ctx.cleanup()

    def test_lesson_carries_agent_id_and_agent_tag(self):
        d = _dec("dec_AAA", "sonnet-4-6")
        out = {"decision_id": "dec_AAA", "verdict": "wrong",
               "pnl_pct": -3.2, "agent_id": "sonnet-4-6"}
        les_path = self._setup([d], [out])
        new = reflector.run()
        self.assertEqual(len(new), 1)
        lesson = new[0]
        self.assertEqual(lesson["agent_id"], "sonnet-4-6")
        self.assertIn("agent_sonnet-4-6", lesson["tags"])
        with open(les_path) as fh:
            on_disk = [json.loads(l) for l in fh if l.strip()]
        self.assertEqual(on_disk[0]["agent_id"], "sonnet-4-6")

    def test_lesson_no_agent_tag_when_absent(self):
        d = _dec("dec_BBB", agent_id=None)
        d.pop("agent_id")
        out = {"decision_id": "dec_BBB", "verdict": "wrong", "pnl_pct": -3.0}
        self._setup([d], [out])
        new = reflector.run()
        self.assertIsNone(new[0]["agent_id"])
        self.assertFalse(any(t.startswith("agent_") for t in new[0]["tags"]))


class RecallerAgentIdFilterTests(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.lessons_path = os.path.join(self.tmp.name, "lessons.jsonl")
        self._patcher = mock.patch.object(
            recaller, "_LESSONS", self.lessons_path)
        self._patcher.start()

    def tearDown(self):
        self._patcher.stop()
        self.tmp.cleanup()

    def _write(self, lessons):
        with open(self.lessons_path, "w") as fh:
            for lesson in lessons:
                fh.write(json.dumps(lesson) + "\n")

    def _lesson(self, lid, agent_id, tags=None):
        return {
            "id": lid, "created_at": "2026-05-15T00:00:00Z",
            "decision_id": "dec_" + lid, "agent_id": agent_id,
            "verdict": "wrong", "symbol": "BTC", "direction": "long",
            "horizon": "24h", "pnl_pct": -3.0,
            "tags": tags or ["coin_BTC", "direction_long"],
            "failure_reasons": [], "takeaway": "t", "snapshot_excerpt": {},
        }

    def test_filter_restricts_to_one_agent(self):
        self._write([
            self._lesson("les_opus", "opus-4-7"),
            self._lesson("les_haiku", "haiku-4-5"),
            self._lesson("les_sonnet", "sonnet-4-6"),
        ])
        result = recaller.recall(symbol="BTC", direction="long",
                                 agent_id="opus-4-7")
        ids = [r["lesson"]["id"] for r in result]
        self.assertEqual(ids, ["les_opus"])

    def test_no_filter_returns_all_matching(self):
        self._write([
            self._lesson("les_opus", "opus-4-7"),
            self._lesson("les_haiku", "haiku-4-5"),
        ])
        result = recaller.recall(symbol="BTC", direction="long")
        self.assertEqual(len(result), 2)

    def test_filter_excludes_lessons_with_no_agent_id(self):
        legacy = self._lesson("les_legacy", agent_id=None)
        self._write([
            self._lesson("les_opus", "opus-4-7"),
            legacy,
        ])
        result = recaller.recall(symbol="BTC", direction="long",
                                 agent_id="opus-4-7")
        self.assertEqual([r["lesson"]["id"] for r in result], ["les_opus"])


if __name__ == "__main__":
    unittest.main()
