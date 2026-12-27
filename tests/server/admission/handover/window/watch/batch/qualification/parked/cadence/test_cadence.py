from copy import deepcopy
from hashlib import sha256
import unittest

from tests.server.admission.handover.window import preimage
from .....boundary import function
from ....build import patch, ROOT
from . import replay
from .build import candidate, pins


class Cadence(unittest.TestCase):
    def test_only_scheduling(self):
        base = patch(preimage.source(preimage.ROOM), wide=True)
        trial = candidate(base, measured=True)
        self.assertEqual(sha256(trial.encode()).hexdigest(), pins(base).measured)
        guarded = candidate(base)
        self.assertEqual(sha256(guarded.encode()).hexdigest(), pins(base).guarded)
        self.assertEqual(function(trial, "make_room"), function(guarded, "make_room"))
        for name in ("give_up", "retirement_budget", "protected_wait", "longest", "accept_some"):
            self.assertEqual(function(base, name), function(trial, name))

    def test_source_drift(self):
        base = patch(preimage.source(preimage.ROOM), wide=True)
        with self.assertRaisesRegex(ValueError, "trial source"):
            candidate(base + " ")

    def test_observations(self):
        bursts, checks, failures = replay.review(replay.HERE)
        self.assertEqual(failures, [
            ("deadline", (0, 8, 7, "wide"), [6]),
            ("deadline", (0, 8, 8, "wide"), [7]),
            ("deadline", (1, 8, 8, "wide"), [7]),
        ])
        self.assertEqual((len(bursts), len(checks)), (28, 26))
        for policy in ("wide", "cadence"):
            group = [row for row in bursts if row["policy"] == policy]
            self.assertEqual(sum(len(r["closed"]) for r in group), 180)
            self.assertEqual(sum(r["reused"] for r in group), 1136)

    def test_independent_interruption(self):
        builds = {r["policy"]: r["sha256"] for r in replay.read(replay.HERE / "bursts.jsonl")}
        self.assertEqual(replay.repeat(replay.HERE / "interrupted.jsonl", builds), [
            ("deadline", (0, 8, 7, "wide"), [6]),
            ("deadline", (0, 8, 8, "wide"), [6, 7]),
            ("interrupted", (0, 16, 3, "cadence")),
        ])

    def test_second_repeat(self):
        builds = {r["policy"]: r["sha256"] for r in replay.read(replay.HERE / "bursts.jsonl")}
        self.assertEqual(replay.repeat(replay.HERE / "repeat.jsonl", builds), [
            ("deadline", (0, 8, 7, "wide"), [6]),
            ("deadline", (0, 8, 8, "wide"), [6, 7]),
            ("deadline", (1, 8, 7, "wide"), [6]),
            ("deadline", (1, 8, 8, "wide"), [6, 7]),
        ])

    def test_repeat_consistency(self):
        rows = replay.read(replay.HERE / "bursts.jsonl")
        builds = {r["policy"]: r["sha256"] for r in rows}
        row = rows[8]
        point = (0, 8, 8, "wide")
        row["sha256"] = builds["cadence"]
        with self.assertRaisesRegex(ValueError, "changed binary"):
            replay.audit(row, point, builds)
        row["sha256"] = builds["wide"]
        row["stamps"][-1][2] = row["elapsed_ns"]
        with self.assertRaisesRegex(ValueError, "capture"):
            replay.audit(row, point, builds)

    def test_deadline_equality(self):
        rows = replay.read(replay.HERE / "bursts.jsonl")
        row = next(r for r in rows if r["policy"] == "cadence" and r["waiting"] == 8)
        point = (0, 8, 8, "cadence")
        last = row["stamps"][-1]
        last[2] = last[0] + replay.WINDOW
        self.assertEqual(replay.audit(row, point, {}), [7])
        last[2] -= 1
        self.assertEqual(replay.audit(row, point, {}), [])

    def test_missed_time_does_not_hide_loss(self):
        row = replay.read(replay.HERE / "bursts.jsonl")[8]
        point = (0, 8, 8, "wide")
        self.assertEqual(replay.audit(row, point, {}), [7])
        for key, replacement, reason in (("closed", list(range(7)), "displacement"),
                                         ("reused", 7, "survivor")):
            changed = deepcopy(row)
            changed[key] = replacement
            with self.assertRaisesRegex(ValueError, reason):
                replay.audit(changed, point, {})
