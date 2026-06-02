import json
import unittest
from unittest import mock

from decision_ledger.adapters import polymarket


def _fake_response(payload):
    body = json.dumps(payload).encode()
    cm = mock.MagicMock()
    cm.__enter__.return_value.read.return_value = body
    cm.__exit__.return_value = False
    return cm


_EVENTS = [
    {
        "title": "Jesus religious event",
        "endDate": "2026-12-31T00:00:00Z",
        "markets": [
            {
                "question": "Will Jesus Christ return before 2027?",
                "endDate": "2026-12-31T00:00:00Z",
                "volume": 9999999.0,
                "outcomePrices": "[\"0.01\", \"0.99\"]",
            },
        ],
    },
    {
        "title": "Bitcoin price targets in 2026",
        "endDate": "2026-12-31T23:59:59Z",
        "markets": [
            {
                "question": "Will Bitcoin reach $100k by end of 2026?",
                "endDate": "2026-12-31T23:59:59Z",
                "volume": 1234567.89,
                "outcomePrices": "[\"0.42\", \"0.58\"]",
            },
            {
                "question": "Bitcoin above $80k on June 1?",
                "endDate": "2026-06-01T00:00:00Z",
                "volume": 88888.0,
                "outcomePrices": ["0.30", "0.70"],
            },
            {
                "question": "Garbage BTC prices",
                "endDate": "2026-07-01T00:00:00Z",
                "volume": "not-a-number",
                "outcomePrices": "not-json",
            },
        ],
    },
    {
        "title": "Ethereum milestones",
        "endDate": "2026-07-01T00:00:00Z",
        "markets": [
            {
                "question": "Ethereum above $3k by July?",
                "endDate": "2026-07-01T00:00:00Z",
                "volume": 555.0,
                "outcomePrices": "[\"0.66\",\"0.34\"]",
            },
        ],
    },
]


class PolymarketTests(unittest.TestCase):
    def test_snapshot_filters_to_btc_and_skips_unrelated(self):
        with mock.patch.object(polymarket.urllib.request, "urlopen",
                                return_value=_fake_response(_EVENTS)):
            snap = polymarket.snapshot("BTC")
        markets = snap["top_markets"]
        self.assertEqual(len(markets), 3)
        questions = [m["q"] for m in markets]
        self.assertTrue(all("ethereum" not in q.lower() for q in questions))
        self.assertTrue(all("jesus" not in q.lower() for q in questions))
        self.assertAlmostEqual(markets[0]["prob"], 0.42)
        self.assertAlmostEqual(markets[0]["volume"], 1234567.89)
        self.assertEqual(markets[0]["end"], "2026-12-31")
        self.assertAlmostEqual(markets[1]["prob"], 0.30)
        self.assertIsNone(markets[2]["prob"])
        self.assertEqual(markets[2]["volume"], 0.0)

    def test_snapshot_filters_to_eth(self):
        with mock.patch.object(polymarket.urllib.request, "urlopen",
                                return_value=_fake_response(_EVENTS)):
            snap = polymarket.snapshot("ETH")
        markets = snap["top_markets"]
        self.assertEqual(len(markets), 1)
        self.assertIn("Ethereum", markets[0]["q"])
        self.assertAlmostEqual(markets[0]["prob"], 0.66)

    def test_snapshot_rejects_unknown_symbol(self):
        with self.assertRaises(ValueError):
            polymarket.snapshot("XRP")

    def test_snapshot_sends_user_agent_header(self):
        captured = {}

        def _fake_urlopen(req, timeout=None):
            captured["req"] = req
            return _fake_response([])

        with mock.patch.object(polymarket.urllib.request, "urlopen",
                                side_effect=_fake_urlopen):
            polymarket.snapshot("BTC")
        ua = (captured["req"].get_header("User-agent")
              or captured["req"].get_header("User-Agent"))
        self.assertIsNotNone(ua)
        self.assertIn("decision-ledger", ua)

    def test_snapshot_truncates_long_question(self):
        big = [{
            "title": "bitcoin big event",
            "endDate": "2026-12-01T00:00:00Z",
            "markets": [{
                "question": "bitcoin " + ("x" * 500),
                "endDate": "2026-12-01T00:00:00Z",
                "volume": 1.0,
                "outcomePrices": "[\"0.5\",\"0.5\"]",
            }],
        }]
        with mock.patch.object(polymarket.urllib.request, "urlopen",
                                return_value=_fake_response(big)):
            snap = polymarket.snapshot("BTC")
        self.assertLessEqual(len(snap["top_markets"][0]["q"]), 140)


if __name__ == "__main__":
    unittest.main()
