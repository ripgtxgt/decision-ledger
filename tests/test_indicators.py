"""Unit tests for indicator helpers (no network)."""
import unittest

from decision_ledger.adapters import _indicators as ind


class IndicatorTests(unittest.TestCase):
    def test_rsi_all_up_is_100(self):
        closes = [float(i) for i in range(1, 30)]
        self.assertAlmostEqual(ind.rsi(closes, 14), 100.0)

    def test_rsi_returns_none_when_too_short(self):
        self.assertIsNone(ind.rsi([1.0, 2.0, 3.0], 14))

    def test_rsi_mid_range_oscillator(self):
        closes = []
        v = 100.0
        for i in range(30):
            v = v + (1 if i % 2 == 0 else -1)
            closes.append(v)
        r = ind.rsi(closes, 14)
        self.assertIsNotNone(r)
        self.assertGreater(r, 30)
        self.assertLess(r, 70)

    def test_adx_needs_minimum_history(self):
        self.assertIsNone(ind.adx([1.0]*5, [0.0]*5, [0.5]*5, 14))

    def test_adx_returns_finite_on_trending_series(self):
        n = 60
        highs = [100.0 + i for i in range(n)]
        lows = [99.0 + i for i in range(n)]
        closes = [99.5 + i for i in range(n)]
        a = ind.adx(highs, lows, closes, 14)
        self.assertIsNotNone(a)
        self.assertGreater(a, 0)
        self.assertLessEqual(a, 100)

    def test_vol_ratio_basic(self):
        vols = [10.0] * 24 + [20.0]
        self.assertAlmostEqual(ind.vol_ratio(vols, 24), 2.0)

    def test_vol_ratio_short_returns_none(self):
        self.assertIsNone(ind.vol_ratio([1.0, 2.0, 3.0], 24))

    def test_ob_imbalance_balanced_is_zero(self):
        bids = [[100.0, 1.0], [99.0, 2.0]]
        asks = [[101.0, 1.0], [102.0, 2.0]]
        self.assertEqual(ind.ob_imbalance(bids, asks), 0.0)

    def test_ob_imbalance_bid_heavy_is_positive(self):
        bids = [[100.0, 10.0]]
        asks = [[101.0, 1.0]]
        self.assertGreater(ind.ob_imbalance(bids, asks), 0.5)


if __name__ == "__main__":
    unittest.main()
