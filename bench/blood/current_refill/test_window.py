import gzip
import json
from unittest import TestCase

from .check_window import HERE, audit, diagnostic, recorded, verify


class WindowTests(TestCase):
    def test_recordings(self):
        lines = list(verify())
        self.assertEqual(lines.count("  expect violates reuse"), 4)
        self.assertEqual(lines.count("  expect violates prompt"), 2)
        self.assertEqual(lines.count("  expect holds"), 10)

    def test_same_count_wrong_replacement(self):
        rows = list(recorded(HERE, "diagnostic"))
        events = rows[0]["events"]
        self.assertEqual(events[-1][0], "A")
        events[-1][1] = (events[-1][1] + 1) % 8
        with self.assertRaises(ValueError):
            diagnostic(rows)

    def test_cannot_substitute_a_different_miss(self):
        with gzip.open(HERE/"window-forward.jsonl.gz", "rt") as f:
            rows = list(map(json.loads, f))
        quiet = next(r for r in rows if r["arm"] == "long" and r["case"] == "quiet")
        quiet["reuse_error"] = "AssertionError"
        with self.assertRaises(ValueError):
            audit(quiet, "long", "quiet")
