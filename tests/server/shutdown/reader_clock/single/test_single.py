import json
import unittest

from .replay import MS, TRIALS, crossing, replay


class SingleReader(unittest.TestCase):
    def setUp(self):
        self.rows = list(map(json.loads, TRIALS.read_text().splitlines()))

    def test_controls(self):
        replay(self.rows)
        for row in self.rows:
            mode = row.pop("mode")
            del row["verdict"]
            self.assertEqual(crossing(row), mode)

    def test_ambiguous_delivery(self):
        row = self.rows[3]
        row["host"]["fired"] = row["stop"] + 1350 * MS
        self.assertEqual(crossing(row), "inconclusive")
        with self.assertRaisesRegex(ValueError, "isolate"):
            replay(self.rows)

    def test_ambiguous_receipt(self):
        row = self.rows[1]
        row["reading"] = row["waiting"]
        self.assertEqual(crossing(row), "inconclusive")
        with self.assertRaisesRegex(ValueError, "isolate"):
            replay(self.rows)

    def test_reject_altered_observations(self):
        row = self.rows[2]
        host = row["host"]
        reader = host["readers"][0]
        for obj, key, value in (
            (row, "mode", "timer"), (row, "timed_out", False), (row, "grace", 1100),
            (row, "received", row["reading"] - 1), (host, "frequency", 1000),
            (host, "callback", 0), (host, "fired", row["stop"] + 949 * MS),
            (reader, "fired", reader["observed"]), (reader, "outcome", "BodyTimeout"),
            (reader, "due", reader["observed"]), (reader, "printed", 0),
            (row["verdict"], "report_checked_ms", 1350), (row["verdict"], "passed", True),
            (row["verdict"], "error", "earlier error"), (self.rows[0]["verdict"], "restart", False),
            (row, "stopped", row["stop"] + 2001 * MS), (row, "stopped", row["checked"] - 1),
            (self.rows[0]["verdict"], "stop_ms", 950), (self.rows[0]["verdict"], "read_ms", 1),
            (row["hashes"], "Checks.dll", "0" * 64),
        ):
            with self.subTest(key=key):
                old, obj[key] = obj[key], value
                with self.assertRaises(ValueError):
                    replay(self.rows)
                obj[key] = old
        with self.assertRaises(ValueError):
            replay(self.rows[:-1])
