import gzip
import json
from unittest import TestCase

from ..return_seat.build import HELPER
from .check_window import boundary, HERE, audit, diagnostic, recorded, verify


class WindowTests(TestCase):
    def test_listener_predicates(self):
        idle = (boundary.LIB / "idle.blood").read_text()
        room = (boundary.LIB / "room.blood").read_text()
        bounded = boundary.policy(boundary.preimage.source(boundary.preimage.ROOM), "bounded")
        self.assertEqual(boundary.function(idle, "allow_claim"), HELPER.strip())
        self.assertEqual(boundary.function(room, "protected_wait"),
                         boundary.function(bounded, "protected_wait"))
        for name in ("idle_count", "longest"):
            self.assertEqual(boundary.function(room, name).count("protected_wait(since, moved, now)"), 1)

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
