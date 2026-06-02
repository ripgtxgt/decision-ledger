"""Tests for core.recaller — tag-overlap top-k retrieval."""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from unittest import mock

from decision_ledger.core import recaller


def _lesson(lid, symbol, direction, tags, created_at, pnl=10.0):
    return {
        "id": lid,
        "created_at": created_at,
        "decision_id": "dec_" + lid,
        "verdict": "wrong",
        "symbol": symbol,
        "direction": direction,
        "horizon": "24h",
        "pnl_pct": pnl,
        "tags": tags,
        "failure_reasons": [],
        "takeaway": "test",
        "snapshot_excerpt": {},
    }


class RecallerTests(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.lessons_path = os.path.join(self.tmp.name, "lessons.jsonl")
        # Patch module-level path constant for the test.
        self._patcher = mock.patch.object(
            recaller, "_LESSONS", self.lessons_path)
        self._patcher.start()

    def tearDown(self):
        self._patcher.stop()
        self.tmp.cleanup()

    def _write_lessons(self, lessons):
        with open(self.lessons_path, "w", encoding="utf-8") as fh:
            for lesson in lessons:
                fh.write(json.dumps(lesson) + "\n")

    def test_returns_empty_when_no_lessons_file(self):
        # No file written.
        result = recaller.recall(symbol="BTC", direction="long")
        self.assertEqual(result, [])

    def test_returns_empty_when_no_matching_tags(self):
        self._write_lessons([
            _lesson("les_a", "BTC", "long",
                    ["coin_BTC", "direction_long", "rsi_overbought",
                     "fg_extreme_greed"],
                    "2026-05-10T00:00:00Z"),
        ])
        # Context is short + oversold + fear -> only coin_BTC overlaps with
        # a long/overbought/greed lesson... wait, coin_BTC will overlap.
        # Use a different coin to force no overlap.
        result = recaller.recall(symbol="ETH", direction="short", rsi=25,
                                 fear_greed=20)
        self.assertEqual(result, [])

    def test_strict_coin_filter(self):
        self._write_lessons([
            _lesson("les_btc", "BTC", "long",
                    ["coin_BTC", "direction_long"], "2026-05-10T00:00:00Z"),
            _lesson("les_eth", "ETH", "long",
                    ["coin_ETH", "direction_long"], "2026-05-10T00:00:00Z"),
        ])
        result = recaller.recall(symbol="BTC", direction="long")
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["lesson"]["id"], "les_btc")

    def test_score_orders_by_overlap_count(self):
        self._write_lessons([
            _lesson("les_a", "BTC", "long",
                    ["coin_BTC"], "2026-05-10T00:00:00Z"),
            _lesson("les_b", "BTC", "long",
                    ["coin_BTC", "direction_long", "rsi_oversold", "fg_fear"],
                    "2026-05-10T00:00:00Z"),
            _lesson("les_c", "BTC", "long",
                    ["coin_BTC", "direction_long"], "2026-05-10T00:00:00Z"),
        ])
        result = recaller.recall(symbol="BTC", direction="long", rsi=28,
                                 fear_greed=30)
        ids = [r["lesson"]["id"] for r in result]
        self.assertEqual(ids[0], "les_b")  # highest overlap
        self.assertEqual(ids[1], "les_c")  # 2 tags
        self.assertEqual(ids[2], "les_a")  # only coin

    def test_recency_breaks_tie(self):
        self._write_lessons([
            _lesson("les_old", "BTC", "long",
                    ["coin_BTC", "direction_long"], "2026-04-01T00:00:00Z"),
            _lesson("les_new", "BTC", "long",
                    ["coin_BTC", "direction_long"], "2026-05-15T00:00:00Z"),
        ])
        result = recaller.recall(symbol="BTC", direction="long", k=2)
        self.assertEqual(result[0]["lesson"]["id"], "les_new")
        self.assertEqual(result[1]["lesson"]["id"], "les_old")

    def test_k_caps_results(self):
        self._write_lessons([
            _lesson("les_{}".format(i), "BTC", "long",
                    ["coin_BTC"], "2026-05-{:02d}T00:00:00Z".format(i + 1))
            for i in range(10)
        ])
        result = recaller.recall(symbol="BTC", k=3)
        self.assertEqual(len(result), 3)

    def test_matches_failure_reason_tags(self):
        # Lesson tagged with crowded_short_at_entry.
        self._write_lessons([
            _lesson("les_short_crowd", "BTC", "short",
                    ["coin_BTC", "direction_short",
                     "fail_crowded_short_at_entry"],
                    "2026-05-15T00:00:00Z"),
            _lesson("les_just_coin", "BTC", "long",
                    ["coin_BTC", "direction_long"],
                    "2026-05-15T00:00:00Z"),
        ])
        # Current ctx: BTC short, L/S=0.5 -> should emit
        # fail_crowded_short_at_entry tag and match les_short_crowd higher.
        result = recaller.recall(symbol="BTC", direction="short",
                                 long_short_ratio=0.5)
        self.assertEqual(result[0]["lesson"]["id"], "les_short_crowd")
        self.assertIn("fail_crowded_short_at_entry",
                      result[0]["matched_tags"])

    def test_returns_matched_tags_in_result(self):
        self._write_lessons([
            _lesson("les_a", "BTC", "long",
                    ["coin_BTC", "direction_long", "rsi_oversold"],
                    "2026-05-10T00:00:00Z"),
        ])
        result = recaller.recall(symbol="BTC", direction="long", rsi=25)
        self.assertEqual(result[0]["score"], 3)
        self.assertEqual(set(result[0]["matched_tags"]),
                         {"coin_BTC", "direction_long", "rsi_oversold"})


class ContextTagTests(unittest.TestCase):
    """Direct sanity checks on _context_tags helper."""

    def test_minimal_context_is_coin_only(self):
        tags = recaller._context_tags(symbol="BTC")
        self.assertEqual(tags, ["coin_BTC"])

    def test_long_crowded_high_funding_emits_failure_tags(self):
        tags = recaller._context_tags(
            symbol="BTC", direction="long", rsi=75, fear_greed=80,
            funding=0.0005, long_short_ratio=2.0,
        )
        self.assertIn("fail_crowded_long_at_entry", tags)
        self.assertIn("fail_high_positive_funding_at_long_entry", tags)
        self.assertIn("fail_long_into_overbought", tags)
        self.assertIn("rsi_overbought", tags)
        self.assertIn("fg_extreme_greed", tags)


if __name__ == "__main__":
    unittest.main()
