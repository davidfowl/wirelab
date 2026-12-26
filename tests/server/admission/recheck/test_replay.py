"""Require the live capture to distinguish a real read from a queue observation."""
from dataclasses import replace
import json
from pathlib import Path
import unittest

from tests.library import busy_timeline
from tests.server.admission.recheck.run import check


class RecheckReplay(unittest.TestCase):
    def setUp(self):
        root = Path(__file__).with_name("fixture")
        self.client = json.loads((root / "1.json").read_text())
        self.events = list(busy_timeline.events(root / "1.log"))

    def test_queued_without_read(self):
        rows = [e for e in self.events if e.name != "recheck_read"]
        with self.assertRaisesRegex(ValueError, "wrong recovery order"):
            check(self.client, rows, 1)

    def test_impossible_count(self):
        rows = [replace(e, value=2) if e.name == "recheck_read" else e for e in self.events]
        with self.assertRaisesRegex(ValueError, "wrong queued or received"):
            check(self.client, rows, 1)

    def test_inconsistent_read(self):
        rows = [replace(e, value=2) if e.name == "read" and e.port == self.client["peer"]
                and e.ns > self.client["send"] else e for e in self.events]
        with self.assertRaisesRegex(ValueError, "inconsistent read results"):
            check(self.client, rows, 1)

    def test_premature_suffix(self):
        client = dict(self.client, suffix=self.client["send"])
        with self.assertRaisesRegex(ValueError, "unexpected event order"):
            check(client, self.events, 1)

    def test_missing_fresh_wait(self):
        rows = [e for e in self.events if not (e.port == self.client["peer"] and
                e.name == "idle" and e.ns > self.client["send"])]
        with self.assertRaisesRegex(ValueError, "wrong recovery order"):
            check(self.client, rows, 1)
