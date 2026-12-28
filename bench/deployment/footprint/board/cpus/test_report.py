"""Offline controls for the TaskBoard CPU placement archive."""
from copy import deepcopy
from itertools import permutations
from unittest import TestCase
from unittest.mock import patch

from ..report import factors
from . import capture, report


class Archive(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pins, cls.rows = factors.read(capture.HERE / "trials.jsonl")

    def test_balanced_work(self):
        windows = report.validate(self.pins, self.rows)
        modes = {"one": ([4], 1), "wide": ([3, 4], 1), "two": ([3, 4], 2)}
        self.assertEqual(windows.keys(), modes.keys())
        for mode, groups in windows.items():
            self.assertEqual(len(groups), 54)
            self.assertEqual(sum(g["checked"] for g in groups), 864_000)
            self.assertEqual(sum(g["final_checked"] for g in groups), 54_000)
            for g in groups:
                self.assertEqual((g["server_cpus"], g["driver_cpus"]), ([0, 1], modes[mode][0]))
        for row in self.rows:
            self.assertEqual((row["processors"], row["gomaxprocs"]), (2, modes[row["mode"]][1]))
        arms = ("stock", "cached", "repeat")
        batches = [[r for r in self.rows if r["batch"] == b] for b in range(1, 7)]
        self.assertCountEqual([tuple(r["arm"] for r in batch[::3]) for batch in batches],
                              permutations(arms))
        for arm in arms:
            orders = [tuple(r["mode"] for r in batch if r["arm"] == arm) for batch in batches]
            self.assertCountEqual(orders, permutations(modes))

    def test_bad_trials(self):
        for name, change in (
            ("missing row", lambda rows: rows.pop()),
            ("wrong order", lambda rows: rows.reverse()),
            ("server slots", lambda rows: rows[0].update(processors=3)),
            ("driver slots", lambda rows: next(r for r in rows if r["mode"] == "wide").update(gomaxprocs=2)),
            ("wrong executable", lambda rows: next(r for r in rows if r["arm"] == "repeat").update(
                binary=self.pins["cached/Store"])),
            ("overlap", lambda rows: rows[0]["cycles"][0].update(close_cpu_ns=rows[0]["total_cpu_ns"])),
        ):
            rows = deepcopy(self.rows)
            change(rows)
            with self.subTest(name=name), self.assertRaises(ValueError):
                report.validate(self.pins, rows)

    def test_bad_window(self):
        for field, value in (("driver_cpus", [1]), ("server_cpus", [0, 1, 2]),
                             ("interval_ns", 49_999_999), ("cpu_ns", 0), ("client_cpu_ns", 0),
                             ("close_cpu_ns", 0), ("close_wall_ns", 0),
                             ("checked", 15_999), ("final_checked", 999), ("progress", [])):
            rows = deepcopy(self.rows)
            rows[-1]["cycles"][-1][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                report.validate(self.pins, rows)

    def test_duplicate_across_modes(self):
        # These modes already share a CPU mask. Only the Go slot count differs.
        rows = deepcopy(self.rows)
        source, target = (next(r for r in rows if r["mode"] == m) for m in ("wide", "two"))
        target.update(total_cpu_ns=source["total_cpu_ns"], cycles=source["cycles"])
        with self.assertRaisesRegex(ValueError, "duplicate wave series"):
            report.validate(self.pins, rows)


class Deadline(TestCase):
    def test_orders(self):
        # For k distinct client marks there are k ties and k+1 gaps
        # for the deadline. The three adjacent marks can each tie or advance.
        cases = set(report.orders())
        self.assertEqual(len(cases), 3 + 3 * 5 + 3 * 7 + 9)
        self.assertIn((0, 0, 0, 0, 0), cases)
        self.assertIn((2, 0, 1, 3, 4), cases)

    def test_shifted_deadline(self):
        # A write that starts exactly on time is already in progress.
        # The correct classifier cannot compensate for an early target.
        case = (1, 0, 1, 2, 3)
        report.check_trace(case, 2)
        with (patch.object(report.paced, "INTERVAL_NS", report.paced.INTERVAL_NS - 1),
              self.assertRaisesRegex(ValueError, "progress")):
            report.check_trace(case, 2)
