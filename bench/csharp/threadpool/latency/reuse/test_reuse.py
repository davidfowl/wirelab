"""Regress the distinction between dispatch, write resumption and recovery."""
import csv
from pathlib import Path
import unittest

from . import progress, report
from .run import order


def samples(name):
    with Path(__file__).with_name(name).open() as source:
        return list(csv.DictReader(source))


class Checks(unittest.TestCase):
    def test_distinct_schedules(self):
        original = list(order())
        self.assertEqual([m for _, _, m in order(True)], [m for _, _, m in original[::-1]])
        self.assertEqual(len(set(original)), 32)
        rows = samples("plain.csv")
        self.assertEqual(len(report.read(rows)["reuse"]), 8)
        for bad in (rows[:-1], rows[1:] + rows[:1], [dict(rows[0], new_connections=1)] + rows[1:]):
            with self.assertRaises(ValueError):
                report.read(bad)
        with self.assertRaises(ValueError):
            report.read(rows, reverse=True)

    def test_resumption_is_separate(self):
        rows = samples("progress.csv")
        progress.validate(rows)
        for label in ("entry", "early", "reuse"):
            index = next(i for i, row in enumerate(rows)
                         if (row["build"], row["phase"], row["wait"]) == (label, "resumed", "sync"))
            good = rows[index]
            for change in (dict(bytes_before_pause=1), dict(window_ms=2100),
                           dict(pool=1-int(good["pool"])), dict(complete=7, pending=1)):
                bad = rows.copy()
                bad[index] = dict(good, **change)
                with self.assertRaises(ValueError):
                    progress.validate(bad)
        with self.assertRaises(ValueError):
            progress.validate(rows[:-1])
