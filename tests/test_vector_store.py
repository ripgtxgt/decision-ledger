"""Phase 3 vector recall: SQLite TF-IDF lesson index."""
from __future__ import annotations

import os
import tempfile
import unittest

from decision_ledger.core import vector_store


def _lesson(lid, symbol="BTC", direction="long", agent_id="opus-4-7",
            takeaway="avoid long on BTC when crowded long at entry",
            tags=None, failure_reasons=None, horizon="24h"):
    return {
        "id": lid,
        "created_at": "2026-05-15T00:00:00Z",
        "decision_id": "dec_" + lid,
        "agent_id": agent_id,
        "verdict": "wrong",
        "symbol": symbol,
        "direction": direction,
        "horizon": horizon,
        "pnl_pct": -3.0,
        "tags": tags or [
            "coin_" + symbol,
            "direction_" + direction,
            "verdict_wrong",
            "rsi_overbought",
            "fg_greed",
            "fail_crowded_long_at_entry",
        ],
        "failure_reasons": failure_reasons or ["crowded_long_at_entry"],
        "takeaway": takeaway,
        "snapshot_excerpt": {},
    }


class VectorStoreTests(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.tmp.name, "lesson_index.sqlite3")

    def tearDown(self):
        self.tmp.cleanup()

    def test_upsert_then_search_top_match(self):
        vector_store.upsert_lesson(
            _lesson("les_a", takeaway="avoid long BTC into crowded long extreme greed"),
            db_path=self.db)
        vector_store.upsert_lesson(
            _lesson("les_b", direction="short",
                    takeaway="short ETH worked into oversold extreme fear",
                    symbol="ETH",
                    tags=["coin_ETH", "direction_short", "rsi_oversold",
                          "fg_extreme_fear"],
                    failure_reasons=["short_into_oversold"]),
            db_path=self.db)

        hits = vector_store.search(
            "long BTC crowded long greed", symbol="BTC", db_path=self.db)
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["lesson"]["id"], "les_a")
        self.assertGreater(hits[0]["score"], 0.0)

    def test_symbol_filter_excludes_other_coin(self):
        vector_store.upsert_lesson(_lesson("les_btc"), db_path=self.db)
        vector_store.upsert_lesson(
            _lesson("les_eth", symbol="ETH",
                    tags=["coin_ETH", "direction_long", "fail_crowded_long_at_entry"]),
            db_path=self.db)
        hits = vector_store.search(
            "crowded long entry", symbol="BTC", db_path=self.db)
        ids = [h["lesson"]["id"] for h in hits]
        self.assertIn("les_btc", ids)
        self.assertNotIn("les_eth", ids)

    def test_agent_id_filter(self):
        vector_store.upsert_lesson(
            _lesson("les_opus", agent_id="opus-4-7"), db_path=self.db)
        vector_store.upsert_lesson(
            _lesson("les_haiku", agent_id="haiku-4-5"), db_path=self.db)
        hits = vector_store.search(
            "crowded long entry", symbol="BTC",
            agent_id="opus-4-7", db_path=self.db)
        ids = [h["lesson"]["id"] for h in hits]
        self.assertEqual(ids, ["les_opus"])

    def test_empty_query_returns_empty(self):
        vector_store.upsert_lesson(_lesson("les_a"), db_path=self.db)
        self.assertEqual(vector_store.search("", db_path=self.db), [])

    def test_missing_db_returns_empty(self):
        self.assertEqual(
            vector_store.search("anything", db_path=self.db), [])

    def test_rebuild_from_jsonl(self):
        jsonl = os.path.join(self.tmp.name, "lessons.jsonl")
        import json as _json
        with open(jsonl, "w") as fh:
            for lid in ("les_x", "les_y", "les_z"):
                fh.write(_json.dumps(_lesson(lid)) + "\n")
        n = vector_store.rebuild_from_jsonl(jsonl_path=jsonl, db_path=self.db)
        self.assertEqual(n, 3)
        stats = vector_store.stats(db_path=self.db)
        self.assertEqual(stats["lessons"], 3)
        self.assertGreater(stats["tokens"], 0)

    def test_upsert_replaces_same_id(self):
        vector_store.upsert_lesson(
            _lesson("les_dup", takeaway="first version"), db_path=self.db)
        vector_store.upsert_lesson(
            _lesson("les_dup", takeaway="second version"), db_path=self.db)
        stats = vector_store.stats(db_path=self.db)
        self.assertEqual(stats["lessons"], 1)


if __name__ == "__main__":
    unittest.main()
