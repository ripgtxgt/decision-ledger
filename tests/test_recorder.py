"""Recorder tests using an injected snapshot (no network calls)."""
import json
import os
import tempfile
import unittest
from unittest import mock

from decision_ledger.core import recorder


FIXTURE_SNAP = {
    "ts": "2026-05-18T07:46:00Z",
    "symbol": "BTC",
    "spot": {"price": 100000.0, "rsi": 55.0, "adx": 22.0,
             "vol_ratio": 1.1, "ob_imbalance": 0.05},
    "fapi": {"price": 100050.0, "rsi": 56.0, "adx": 23.0,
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


class RecorderTests(unittest.TestCase):
    def test_record_appends_jsonl(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake_jsonl = os.path.join(tmp, "decisions.jsonl")
            with mock.patch.object(recorder, "_DATA_DIR", tmp), \
                 mock.patch.object(recorder, "_DECISIONS", fake_jsonl):
                rec = recorder.record(
                    symbol="BTC", direction="long", target=105000.0,
                    horizon="24h", reasoning="test",
                    snap=FIXTURE_SNAP,
                )
                self.assertEqual(rec["symbol"], "BTC")
                self.assertEqual(rec["status"], "pending")
                self.assertTrue(rec["id"].startswith("dec_"))
                with open(fake_jsonl) as fh:
                    lines = fh.readlines()
                self.assertEqual(len(lines), 1)
                parsed = json.loads(lines[0])
                self.assertEqual(parsed["id"], rec["id"])
                self.assertEqual(parsed["snapshot"]["basis"], -50.0)

    def test_record_rejects_bad_direction(self):
        with self.assertRaises(ValueError):
            recorder.record("BTC", "sideways", None, "24h", "x", snap=FIXTURE_SNAP)

    def test_record_rejects_bad_horizon(self):
        with self.assertRaises(ValueError):
            recorder.record("BTC", "long", None, "1y", "x", snap=FIXTURE_SNAP)


if __name__ == "__main__":
    unittest.main()
