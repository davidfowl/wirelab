"""Recheck the three-worker clock and both sides of the stop allowance."""
from copy import deepcopy
import json
from pathlib import Path
import unittest

from tests.server.shutdown import writer


def samples(name):
    path = Path(__file__).with_name("results") / (name + ".jsonl")
    return [json.loads(line) for line in path.read_text().splitlines()]


class StopPhases(unittest.TestCase):
    def setUp(self):
        self.rows = samples("controls")
        self.raw = self.rows[0]["raw"]

    def test_complete_schedules(self):
        for name, count in (("pairs", 4), ("repeat", 12)):
            expected = [(i, busy) for i in range(1, count + 1)
                        for busy in ((False, True) if i % 2 else (True, False))]
            rows = samples(name)
            self.assertEqual([(r["pair"], r["competing"]) for r in rows], expected)
            self.assertTrue(all(r["cpu"] == 0 and r["delay_ms"] == 0 and writer.check(r) for r in rows))
        for rows, normal in ((self.rows, 3), (samples("independent"), 1)):
            self.assertEqual([r["first_late"] for r in rows], [None] * normal + ["released", "reporting"])
            self.assertTrue(all(writer.check(row) for row in rows))

    def test_equality_uses_nanoseconds(self):
        self.raw["observed"] = self.raw["sent"] + 2_000_000_000
        self.assertIsNone(writer.timeline(self.raw)["first_late"])
        self.raw["observed"] += 1
        self.assertEqual(writer.timeline(self.raw)["first_late"], "observed")

    def test_identify_by_port_not_completion_order(self):
        self.raw["lines"][1:] = reversed(self.raw["lines"][1:])
        self.assertEqual(writer.timeline(self.raw)["ms"], self.rows[0]["ms"])
        self.raw["writer_port"] = 0
        with self.assertRaisesRegex(ValueError, "distinct peers"):
            writer.timeline(self.raw)

    def test_reject_lost_or_duplicate_worker(self):
        self.raw["lines"][1] = self.raw["lines"][2]
        with self.assertRaisesRegex(ValueError, "distinct peers"):
            writer.timeline(self.raw)
        self.raw["lines"].pop()
        with self.assertRaisesRegex(ValueError, "distinct peers"):
            writer.timeline(self.raw)

    def test_reject_inverted_disposal(self):
        line = self.raw["lines"][1]
        self.raw["lines"][1] = line.replace("dispose_start", "temp").replace(
            "dispose_end", "dispose_start").replace("temp", "dispose_end")
        with self.assertRaisesRegex(ValueError, "worker lifecycle"):
            writer.timeline(self.raw)

    def test_reject_missing_partial_output(self):
        for count in (0, writer.shutdown.LENGTH):
            self.raw["prefix"] = count
            with self.assertRaisesRegex(ValueError, "truncated"):
                writer.timeline(self.raw)

    def test_reject_invented_stop_time_or_restart(self):
        for report in ({"restart": True}, {"restart": True, "stop_ms": 9999},
                       {"restart": True, "stop_ms": 960}, {"stop_ms": 1020.6}):
            with self.assertRaisesRegex(ValueError, "timely"):
                writer.check(dict(self.rows[0], portable=report))

    def test_reject_mislabeled_controls(self):
        for control in self.rows[-2:]:
            other = "release" if control["delay_at"] == "report" else "report"
            for edit in (dict(delay_at=other), dict(delay_ms=9999), dict(portable={"restart": True})):
                with self.assertRaisesRegex(ValueError, "isolate"):
                    writer.check(dict(control, **edit))
            row = deepcopy(control)
            row["first_late"] = None
            with self.assertRaisesRegex(ValueError, "disagrees"):
                writer.check(row)
