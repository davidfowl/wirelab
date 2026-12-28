"""Tie the disposable schedule to the native/Lean comparison and retained bursts."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess
from unittest import TestCase

from tests.server.admission.handover.window.watch import boundary
from tests.server.admission.handover.window.watch.batch.qualification.parked.cadence import build
from . import spacing


def rows():
    return list(map(json.loads, Path(__file__).with_name("spacing.jsonl").read_text().splitlines()))


class SpacingTests(TestCase):
    def test_clock_rule(self):
        old = build.patch(boundary.preimage.source(boundary.preimage.ROOM), wide=True)
        base = subprocess.check_output(["git", "show", spacing.BASE + ":src/blood/room.blood"],
                                       cwd=spacing.ROOT, text=True)
        self.assertEqual(sha256(base.encode()).hexdigest(),
                         "4a28045e8ef51119670557f318e41cc7b617ad2c20ac6d302d992599b8180303")
        trial = spacing.candidate(base)
        self.assertEqual(boundary.function(trial, "following_scan"),
                         boundary.function(build.candidate(old), "following_scan"))
        self.assertEqual(boundary.function(trial, "give_up"), boundary.function(base, "give_up"))

    def test_two_orders(self):
        plan = [(name, n) for n in (8, 1, 7)
                for name in ("integrated", "spaced", "spaced", "integrated")]
        for row, (name, count) in zip(rows(), plan, strict=True):
            self.assertEqual(row["closed"], list(range(count)))
            self.assertEqual(row["reused"], 8)
            if name == "integrated" and count > 1:
                self.assertEqual(row["error"], "ValueError('deadline')")
                with self.assertRaisesRegex(ValueError, "admission deadline"):
                    spacing.check(row, name, count)
            else:
                self.assertNotIn("error", row)
                spacing.check(row, name, count)

    def test_swapped_build(self):
        row = rows()[1]
        row["sha256"] = spacing.INTEGRATED
        with self.assertRaisesRegex(ValueError, "wrong executable"):
            spacing.check(row, "spaced", 8)

    def test_unearned_vacancy(self):
        row = rows()[1]
        row["reused"] -= 1
        with self.assertRaisesRegex(ValueError, "missing survivor"):
            spacing.check(row, "spaced", 8)
