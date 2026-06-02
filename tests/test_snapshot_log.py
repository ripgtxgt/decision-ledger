"""snapshot_log tests with injected snapshots (no network)."""
import json
import os
import tempfile
import unittest
from unittest import mock

from decision_ledger.core import snapshot_log


FIXTURE_SNAP_BTC = {
    "ts": "2026-05-18T10:00:00Z",
    "symbol": "BTC",
    "spot": {"price": 76900.0, "rsi": 33.0, "adx": 30.0,
             "vol_ratio": 0.9, "ob_imbalance": -0.02},
    "fapi": {"price": 76920.0, "rsi": 33.5, "adx": 30.5,
             "vol_ratio": 0.95, "ob_imbalance": -0.01,
             "funding": 5e-05, "oi_change_1h": 0.001,
             "long_short_ratio": 1.2, "taker_buy_sell": 1.0},
    "basis": -20.0,
    "fear_greed": {"value": 30, "classification": "Fear", "ts": 1779062400},
    "bviv": None, "polymarket_signal": None, "macro_phase": None,
    "smart_money": {"long_short_ratio": 1.2, "taker_buy_sell": 1.0,
                     "source": "fixture"},
    "errors": {},
}


class SnapshotLogTests(unittest.TestCase):
    def test_append_writes_single_jsonl_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = os.path.join(tmp, "snapshots.jsonl")
            with mock.patch.object(snapshot_log, "_DATA_DIR", tmp), \
                 mock.patch.object(snapshot_log, "_SNAPSHOTS", fake):
                ret = snapshot_log.append("BTC", snap=FIXTURE_SNAP_BTC)
                self.assertEqual(ret["symbol"], "BTC")
                self.assertEqual(ret["spot"]["price"], 76900.0)
                with open(fake) as fh:
                    lines = fh.readlines()
                self.assertEqual(len(lines), 1)
                parsed = json.loads(lines[0])
                self.assertEqual(parsed["symbol"], "BTC")
                self.assertEqual(parsed["basis"], -20.0)

    def test_append_appends_not_overwrites(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = os.path.join(tmp, "snapshots.jsonl")
            with mock.patch.object(snapshot_log, "_DATA_DIR", tmp), \
                 mock.patch.object(snapshot_log, "_SNAPSHOTS", fake):
                snapshot_log.append("BTC", snap=FIXTURE_SNAP_BTC)
                snapshot_log.append("BTC", snap=FIXTURE_SNAP_BTC)
                snapshot_log.append("BTC", snap=FIXTURE_SNAP_BTC)
                with open(fake) as fh:
                    self.assertEqual(len(fh.readlines()), 3)

    def test_append_rejects_symbol_mismatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = os.path.join(tmp, "snapshots.jsonl")
            with mock.patch.object(snapshot_log, "_DATA_DIR", tmp), \
                 mock.patch.object(snapshot_log, "_SNAPSHOTS", fake):
                with self.assertRaises(ValueError):
                    snapshot_log.append("ETH", snap=FIXTURE_SNAP_BTC)
                self.assertFalse(os.path.exists(fake))


if __name__ == "__main__":
    unittest.main()
