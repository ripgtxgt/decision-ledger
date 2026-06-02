import json
import os
import tempfile
import unittest

from decision_ledger.adapters import macro_calendar


def _write(events, path):
    with open(path, "w", encoding="utf-8") as fh:
        json.dump({"events": events}, fh)


class MacroCalendarTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
        tmp.close()
        self.path = tmp.name

    def tearDown(self):
        if os.path.exists(self.path):
            os.unlink(self.path)

    def test_pre_fomc_within_48h(self):
        _write([
            {"name": "May FOMC", "date": "2026-05-20T18:00:00Z", "kind": "FOMC"},
        ], self.path)
        snap = macro_calendar.snapshot("2026-05-19T10:00:00Z", path=self.path)
        self.assertEqual(snap["phase"], "pre-FOMC")
        self.assertEqual(snap["next_event"]["kind"], "FOMC")
        self.assertAlmostEqual(snap["next_event"]["hours_until"], 32.0)

    def test_post_cpi_within_24h(self):
        _write([
            {"name": "Apr CPI", "date": "2026-05-18T12:30:00Z", "kind": "CPI"},
            {"name": "Q2 earnings", "date": "2026-06-01T00:00:00Z", "kind": "EARNINGS"},
        ], self.path)
        snap = macro_calendar.snapshot("2026-05-19T00:30:00Z", path=self.path)
        self.assertEqual(snap["phase"], "post-CPI")
        self.assertEqual(snap["next_event"]["kind"], "EARNINGS")

    def test_calm_when_no_high_impact_near(self):
        _write([
            {"name": "Q2 Earnings", "date": "2026-07-15T00:00:00Z", "kind": "EARNINGS"},
        ], self.path)
        snap = macro_calendar.snapshot("2026-05-18T00:00:00Z", path=self.path)
        self.assertEqual(snap["phase"], "calm")
        self.assertEqual(snap["next_event"]["kind"], "EARNINGS")

    def test_missing_file_returns_calm(self):
        snap = macro_calendar.snapshot("2026-05-18T00:00:00Z",
                                       path="/nonexistent/calendar.json")
        self.assertEqual(snap["phase"], "calm")
        self.assertIsNone(snap["next_event"])

    def test_skips_malformed_event_entries(self):
        _write([
            {"name": "Broken", "date": "not-a-date", "kind": "FOMC"},
            {"name": "Good FOMC", "date": "2026-05-20T18:00:00Z", "kind": "FOMC"},
        ], self.path)
        snap = macro_calendar.snapshot("2026-05-19T10:00:00Z", path=self.path)
        self.assertEqual(snap["next_event"]["name"], "Good FOMC")


if __name__ == "__main__":
    unittest.main()
