"""Replay the #275 client counts and challenge the live check without a build."""
from contextlib import redirect_stdout
import csv
from io import StringIO
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from .. import check

ARCHIVE = Path(__file__).resolve().parents[3] / "shutdown/handover/blood/admission.csv"


class AdmissionCheck(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with ARCHIVE.open(newline="") as stream:
            cls.rows = {(r["run"], int(r["order"])): {
                k: json.loads(v) for k, v in r.items() if k not in ("run", "order", "build")
            } for r in csv.DictReader(stream)}
        cls.clean = cls.rows["pairs", 1]

    def run_trials(self, *rows, change=None):
        out = StringIO()
        with redirect_stdout(out), patch.object(check, "trial", side_effect=rows) as trial:
            result = check.fault("/local/build/hello", 8, server="blood", change=change)
        self.assertNotIn("/local/build", out.getvalue())
        self.assertEqual(trial.call_count, len(rows))
        return result, [json.loads(line) for line in out.getvalue().splitlines()]

    def test_archived_crowded_trials(self):
        # All four failures among 44 trials, including a noticed EOF with
        # no failed request and two failed reused requests with no noticed EOF.
        expected = {("pairs", 3): (1, 0, 1), ("pin", 4): (2, 0, 0),
                    ("pin", 5): (0, 0, 1), ("pin", 6): (1, 0, 1)}
        self.assertEqual(len(self.rows), 44)
        self.assertEqual({key for key, row in self.rows.items()
                          if check.violation("crowded", row)}, set(expected))
        for key, counts in expected.items():
            seen, [report] = self.run_trials(self.rows[key])
            self.assertEqual(seen, check.SILENT)
            self.assertEqual(report["violation"], seen)
            self.assertEqual((report["server"], report["slots"], report["phase"]), ("blood", 8, "crowded"))
            self.assertEqual(report["workload"], dict(clients=16, seconds=3, slow=.05, seed=1, batch=1))
            self.assertEqual(report["observed"], self.rows[key])
            self.assertEqual(tuple(report["observed"][k] for k in ("lost", "lost_new", "noticed")), counts)

    def test_crowded_boundary_and_precedence(self):
        for change, expected in [
            (dict(shortest_ms=100), None), (dict(shortest_ms=99.999), check.EARLY),
            (dict(announced=0, shortest_ms=None), "no close at all"),
            (dict(lost_new=1, shortest_ms=99), check.SILENT),
            (dict(noticed=1, announced=0, shortest_ms=None), check.SILENT),
        ]:
            self.assertEqual(check.violation("crowded", dict(self.clean, **change)), expected)

    def test_full_and_paired(self):
        full = dict(self.clean, announced=0, shortest_ms=None)
        seen, [report] = self.run_trials(self.clean, self.clean)
        self.assertEqual(seen, check.NOBODY)
        self.assertEqual(report["workload"], dict(clients=8, seconds=1.5, slow=0, seed=2, batch=1))
        for counter in ("lost", "lost_new", "cut"):
            paired = dict(self.clean, **{counter: 1})
            seen, [report] = self.run_trials(self.clean, full, paired)
            self.assertEqual(seen, check.CUT)
            self.assertEqual(report["workload"], dict(clients=16, seconds=1.5, slow=.05, seed=3, batch=2))
            self.assertEqual(report["observed"], paired)
        self.assertEqual(self.run_trials(self.clean, full, dict(self.clean, noticed=1), self.clean), (None, []))

    def test_first_pause(self):
        full = dict(self.clean, announced=0, shortest_ms=None)
        for change, expected in [
            (dict(lost=1), check.SILENT), (dict(noticed=1), check.SILENT),
            (dict(shortest_ms=99), check.EARLY), (dict(announced=0, shortest_ms=None), "no close at all"),
        ]:
            row = dict(self.clean, **change)
            seen, [report] = self.run_trials(self.clean, full, self.clean, row)
            self.assertEqual((seen, report["phase"], report["observed"]), (expected, "first pause", row))
            self.assertEqual(report["workload"], dict(clients=16, seconds=1.5, slow=.05, seed=12, batch=1))

    def test_unrelated_loss_cannot_confirm_a_control(self):
        change = "never announce"
        with self.assertRaisesRegex(AssertionError, "fresh request"):
            self.run_trials(dict(self.clean, lost_new=1), change=change)
        seen, [report] = self.run_trials(self.rows["pin", 5], change=change)
        self.assertEqual((seen, report["change"]), (check.SILENT, change))
        change = "ignore a request in the buffer"
        full = dict(self.clean, announced=0, shortest_ms=None)
        for counter in ("lost", "lost_new"):
            with self.assertRaisesRegex(AssertionError, "first paired reply"):
                self.run_trials(self.clean, full, dict(self.clean, **{counter: 1}), change=change)
        seen, reports = self.run_trials(self.clean, full, dict(self.clean, cut=1, lost=1), change=change)
        self.assertEqual((seen, reports[-1]["change"]), (check.CUT, change))
