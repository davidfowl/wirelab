import json
from itertools import combinations
from math import nan
from statistics import median
import unittest

from . import capture, jit, report


class Pairs(unittest.TestCase):
    def test_balanced(self):
        order = list(capture.schedule())
        self.assertEqual(len(order), 24)
        cells = [(name, warm) for name in ("C#", "Blood") for warm in (200000, 500000)]
        for x, y in combinations(cells, 2):
            self.assertEqual(3, sum(order.index((i, *x)) < order.index((i, *y)) for i in range(6)))

    def test_archives(self):
        for revision in ("bd5c8d55", "e5ca4181", "33f09d0b"):
            self.assertEqual(len(report.archive(revision)), 10)
        old = report.archive("bd5c8d55")
        self.assertEqual(median(old[i, "Blood"]["rps"] for i in range(1, 6)), 47967)

    def rows(self):
        with (report.HERE / "timing.jsonl").open() as src:
            return list(map(json.loads, src))

    def test_same_artifacts(self):
        rows = self.rows()
        self.assertEqual(len(report.replay(rows)), 24)
        builds = rows[0]["digests"]
        diagnostics = jit.load(report.HERE / "jit.jsonl")
        self.assertEqual(len(diagnostics), 6)
        for row in diagnostics:
            for name in jit.FILES:
                self.assertEqual(builds[name], row["ids"][name])
            self.assertEqual(builds["load"], row["ids"]["client"])

    def test_rejects_unmatched_runs(self):
        rows = self.rows()
        for series in (rows[:-1], rows + rows[-1:], rows[::-1]):
            with self.assertRaises(ValueError):
                report.replay(series)
        for k, v in (("sockets", 100), ("senders", 8), ("requests", 39999),
                     ("new_connections", -1), ("cpu_us_per_request", nan),
                     ("p99_us", 0.1), ("digests", {})):
            with self.subTest(field=k), self.assertRaises(ValueError):
                report.replay([rows[0], dict(rows[1], **{k: v}), *rows[2:]])
