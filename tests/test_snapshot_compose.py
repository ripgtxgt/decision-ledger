import unittest
from unittest import mock

from decision_ledger.core import snapshot


_SPOT = {"price": 77500.0, "rsi": 50.0, "adx": 20.0, "vol_ratio": 1.0, "ob_imbalance": 0.0}
_FAPI = {"price": 77450.0, "rsi": 51.0, "adx": 21.0, "vol_ratio": 1.1, "ob_imbalance": 0.0,
         "funding": 0.0001, "oi_change_1h": 0.0, "long_short_ratio": 1.0, "taker_buy_sell": 1.0}
_FG = {"value": 30, "classification": "Fear", "ts": 1747570000}
_SM = {"long_short_ratio": 1.0, "taker_buy_sell": 1.0, "source": "binance_fapi"}
_DVOL = {"dvol": 49.5, "ts_ms": 1747575600000}
_POLY = {"top_markets": [{"q": "Will BTC reach $100k?", "prob": 0.42,
                            "volume": 1.0e6, "end": "2026-12-31"}]}
_MACRO = {"phase": "pre-FOMC",
          "next_event": {"name": "FOMC", "date": "2026-05-20T18:00:00Z",
                          "kind": "FOMC", "hours_until": 32.0}}


class SnapshotComposeTests(unittest.TestCase):
    def test_build_wires_all_adapters(self):
        with mock.patch.object(snapshot.binance_spot, "snapshot", return_value=_SPOT), \
             mock.patch.object(snapshot.binance_fapi, "snapshot", return_value=_FAPI), \
             mock.patch.object(snapshot.fear_greed, "snapshot", return_value=_FG), \
             mock.patch.object(snapshot.smart_money, "snapshot", return_value=_SM), \
             mock.patch.object(snapshot.deribit_iv, "snapshot", return_value=_DVOL), \
             mock.patch.object(snapshot.polymarket, "snapshot", return_value=_POLY), \
             mock.patch.object(snapshot.macro_calendar, "snapshot", return_value=_MACRO):
            snap = snapshot.build("BTC")
        self.assertEqual(snap["symbol"], "BTC")
        self.assertEqual(snap["bviv"], _DVOL)
        self.assertEqual(snap["polymarket_signal"], _POLY)
        self.assertEqual(snap["macro_phase"], _MACRO)
        self.assertEqual(snap["basis"], 50.0)
        self.assertEqual(snap["errors"], {})

    def test_build_degrades_when_new_adapters_fail(self):
        def boom(*a, **kw):
            raise RuntimeError("simulated failure")
        with mock.patch.object(snapshot.binance_spot, "snapshot", return_value=_SPOT), \
             mock.patch.object(snapshot.binance_fapi, "snapshot", return_value=_FAPI), \
             mock.patch.object(snapshot.fear_greed, "snapshot", return_value=_FG), \
             mock.patch.object(snapshot.smart_money, "snapshot", return_value=_SM), \
             mock.patch.object(snapshot.deribit_iv, "snapshot", side_effect=boom), \
             mock.patch.object(snapshot.polymarket, "snapshot", side_effect=boom), \
             mock.patch.object(snapshot.macro_calendar, "snapshot", side_effect=boom):
            snap = snapshot.build("ETH")
        self.assertIsNone(snap["bviv"])
        self.assertIsNone(snap["polymarket_signal"])
        self.assertIsNone(snap["macro_phase"])
        self.assertIn("deribit_iv", snap["errors"])
        self.assertIn("polymarket", snap["errors"])
        self.assertIn("macro_calendar", snap["errors"])


if __name__ == "__main__":
    unittest.main()
