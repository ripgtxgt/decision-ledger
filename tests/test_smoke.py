"""Smoke test - package imports & version present."""
import unittest


class SmokeTest(unittest.TestCase):
    def test_import(self):
        import decision_ledger
        self.assertTrue(hasattr(decision_ledger, "__version__"))

    def test_adapters_importable(self):
        from decision_ledger.adapters import (
            binance_spot, binance_fapi, deribit_iv,
            fear_greed, polymarket, macro_calendar, smart_money,
        )
        self.assertTrue(all([
            binance_spot, binance_fapi, deribit_iv,
            fear_greed, polymarket, macro_calendar, smart_money,
        ]))

    def test_core_importable(self):
        from decision_ledger.core import snapshot, recorder, reviewer, reflector, recaller
        self.assertTrue(all([snapshot, recorder, reviewer, reflector, recaller]))


if __name__ == "__main__":
    unittest.main()
