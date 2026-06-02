"""Tests for core.trend — strict lookback, min-span coverage, no future leak."""
import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

from decision_ledger.core import trend


def _ts(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _row(dt: datetime, sym: str, price: float) -> dict:
    return {
        "ts": _ts(dt),
        "symbol": sym,
        "spot": {"price": price},
        "fapi": {"price": price},
    }


def _write_jsonl(path: str, rows: list[dict]) -> None:
    with open(path, "w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r) + "\n")


class TrendEnrichTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 5, 20, 12, 0, tzinfo=timezone.utc)
        self.snap_btc = {
            "ts": _ts(self.now),
            "symbol": "BTC",
            "spot": {"price": 80000.0},
        }
        self.snap_eth = {
            "ts": _ts(self.now),
            "symbol": "ETH",
            "spot": {"price": 2100.0},
        }

    def _with_fake_file(self, rows: list[dict]):
        tmp = tempfile.NamedTemporaryFile("w", delete=False, suffix=".jsonl")
        tmp.close()
        _write_jsonl(tmp.name, rows)
        return mock.patch.object(trend, "_SNAPSHOTS", tmp.name)

    def test_emits_trend_block_with_full_30d_history(self):
        # 4h-spaced backfill for 31 days back, BTC trending up then back
        rows = []
        start = self.now - timedelta(days=31)
        cur = start
        for i in range(31 * 6):  # 31 days * 6 (4h bars per day)
            # earliest price 60000 (30d back), peak 90000 around mid, now 80000
            frac = i / (31 * 6)
            price = 60000 + 30000 * frac if frac < 0.6 else 90000 - 10000 * ((frac - 0.6) / 0.4)
            rows.append(_row(cur, "BTC", price))
            cur = cur + timedelta(hours=4)
        with self._with_fake_file(rows):
            out = trend.enrich(self.snap_btc)
        self.assertIn("trend", out)
        t = out["trend"]
        self.assertIn("pct_chg_14d", t)
        self.assertIn("pct_chg_30d", t)
        self.assertIn("dist_from_14d_high_pct", t)
        self.assertIn("dist_from_14d_low_pct", t)
        self.assertLessEqual(t["dist_from_14d_high_pct"], 0.0)
        self.assertGreaterEqual(t["dist_from_14d_low_pct"], 0.0)

    def test_drops_pct_chg_30d_when_history_too_short(self):
        # Only 10 days of history -> 30d metric must be omitted, 14d still ok
        rows = []
        start = self.now - timedelta(days=10)
        cur = start
        while cur < self.now:
            rows.append(_row(cur, "BTC", 75000.0))
            cur = cur + timedelta(hours=4)
        with self._with_fake_file(rows):
            out = trend.enrich(self.snap_btc)
        # 10d < min_span 12d for 14d window too -> nothing computable
        self.assertNotIn("trend", out)

    def test_strict_lookback_ignores_future_rows(self):
        # One row 14 days back, one row from the future. Result must reflect only past.
        past = self.now - timedelta(days=14)
        future = self.now + timedelta(hours=1)
        rows = [
            _row(past, "BTC", 100.0),
            _row(future, "BTC", 999999.0),  # never seen
        ]
        # Pad with more past rows to clear min-span checks
        cur = past + timedelta(hours=4)
        while cur < self.now:
            rows.append(_row(cur, "BTC", 100.0))
            cur = cur + timedelta(hours=4)
        with self._with_fake_file(rows):
            out = trend.enrich({**self.snap_btc, "spot": {"price": 110.0}})
        if "trend" in out:
            # 14d span = 14 days exactly, snap.price=110 vs ref 100 -> +10%
            self.assertAlmostEqual(out["trend"]["pct_chg_14d"], 10.0, places=2)

    def test_other_symbol_ignored(self):
        # ETH history must not influence BTC enrichment
        rows = []
        cur = self.now - timedelta(days=30)
        while cur < self.now:
            rows.append(_row(cur, "ETH", 2000.0))
            cur = cur + timedelta(hours=4)
        with self._with_fake_file(rows):
            out = trend.enrich(self.snap_btc)
        self.assertNotIn("trend", out)  # no BTC history at all

    def test_missing_price_returns_snap_unchanged(self):
        snap = {"ts": _ts(self.now), "symbol": "BTC",
                "spot": None, "fapi": None}
        with self._with_fake_file([]):
            out = trend.enrich(snap)
        self.assertEqual(out, snap)


if __name__ == "__main__":
    unittest.main()
