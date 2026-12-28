"""Deadline decisions and archive checks for the paired TaskBoard marks."""
from collections import Counter
from unittest import TestCase
from unittest.mock import patch

from . import report


class Stages(TestCase):
    def setUp(self):
        self.enterContext(patch.object(report, "WAVES", 2))
        # The second wave has no waiting GETs but narrows the clock range.
        self.group = dict(interval_ns=20, release_lag_ns=[0, 10], wave_ns=[30, 10],
                          offsets=[[-1, 5], [0, 2]], progress=[[0, 0, 0, 1, 999, 0], [0, 0, 0, 0, 1000, 0]],
                          waiting=[[[-13, 0, 10, 0, 3, 4, 5]], []])

    def test_ties_at_either_endpoint(self):
        for marks, stage in (
            ((3, 4, 5, 6), 0),
            ((0, 3, 4, 5), 1),
            ((0, 0, 3, 4), 2),
            ((-2, -1, 0, 11), 3),  # Send resumed after the client checked.
            ((-3, -2, -1, 0), 4),
            ((-2, 0, 2, 3), 5),   # Write started exactly at the upper bound.
        ):
            with self.subTest(marks=marks):
                self.group["waiting"][0][0][3:] = marks
                self.assertEqual(list(report.stages(self.group)), [((0, 2, 0, *marks), stage)])

    def test_no_clock_uncertainty(self):
        self.group["offsets"][1] = [0, 0]
        self.group["waiting"][0][0][3:] = [0, 0, 0, 0]
        self.assertEqual(list(report.stages(self.group)), [((0, 0, 0, 0, 0, 0, 0), 4)])

    def test_invalid_offsets(self):
        for offsets in (
            [[0, 2]], [[-1, 5], [-1, 2]], [[1, 5], [0, 0]], [[-1, -1], [0, 2]],
            # The shared interval fits, but this GET rules out part of its wave's interval.
            [[-7, 5], [0, 2]], [[-1, 14], [0, 2]],
        ):
            with self.subTest(offsets=offsets), self.assertRaises(ValueError):
                list(report.stages(dict(self.group, offsets=offsets)))

    def test_missing_or_invalid_marks(self):
        for records in ([], [[-13, 0, 10, 0, 3, 4]], [[-13, 0, 10, 3, 2, 4, 5]],
                        [[-13, 1, 10, 0, 3, 4, 5]], [[-13, 0, 0, 0, 3, 4, 5]]):
            with self.subTest(records=records), self.assertRaises(ValueError):
                list(report.stages(dict(self.group, waiting=[records, []])))


class Archive(TestCase):
    def test_every_waiting_get(self):
        pins, rows = report.factors.read(report.HERE / "marks.jsonl")
        groups, cases = report.validate(pins, rows)
        self.assertEqual(len(groups), 18)
        self.assertEqual(sum(g["checked"] for g in groups), 288_000)
        for group, results in zip(groups, cases, strict=True):
            self.assertEqual(len(results), sum(p[3] for p in group["progress"]))
            width = min(hi for _, hi in group["offsets"])
            # A mark after zero but within the interval makes the stage uncertain.
            expected = Counter()
            for wave in group["waiting"]:
                for *_, first, dispatch, write, resumed in wave:
                    marks = first, dispatch, write, resumed
                    expected[5 if any(0 < m <= width for m in marks) else sum(m <= 0 for m in marks)] += 1
            self.assertEqual(Counter(stage for _, stage in results), expected)
