import json
import unittest
from unittest import mock

from decision_ledger.adapters import deribit_iv


def _fake_response(payload):
    body = json.dumps(payload).encode()
    cm = mock.MagicMock()
    cm.__enter__.return_value.read.return_value = body
    cm.__exit__.return_value = False
    return cm


class DeribitIVTests(unittest.TestCase):
    def test_snapshot_returns_last_close(self):
        rows = [
            [1747575540000, 49.0, 50.0, 48.5, 49.5],
            [1747575600000, 49.5, 51.0, 49.4, 50.7],
        ]
        payload = {"result": {"data": rows, "continuation": None}}
        with mock.patch.object(deribit_iv.urllib.request, "urlopen",
                                return_value=_fake_response(payload)):
            snap = deribit_iv.snapshot("BTC")
        self.assertEqual(snap, {"dvol": 50.7, "ts_ms": 1747575600000})

    def test_snapshot_rejects_unknown_symbol(self):
        with self.assertRaises(ValueError):
            deribit_iv.snapshot("XRP")

    def test_snapshot_raises_when_empty(self):
        payload = {"result": {"data": [], "continuation": None}}
        with mock.patch.object(deribit_iv.urllib.request, "urlopen",
                                return_value=_fake_response(payload)):
            with self.assertRaises(RuntimeError):
                deribit_iv.snapshot("ETH")


if __name__ == "__main__":
    unittest.main()
