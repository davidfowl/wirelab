"""Guard the fixed-length bound, balanced order and original gate results."""
from collections import Counter
import csv
from pathlib import Path
import shutil
import tempfile
import unittest

from . import compare, sizes

HERE = Path(__file__).parent


class Capacity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.plan = sizes.cases()
        with (HERE / "sizes.csv").open() as stream:
            next(stream)
            next(stream)
            cls.rows = [tuple(map(int, r)) for r in csv.reader(stream)]

    def test_records(self):
        sizes.verify(self.rows, self.plan)
        self.assertEqual(len(self.rows), 40)
        self.assertEqual([r[-1] for r in self.rows if not r[0] and r[1] == sizes.LIMIT],
                         [sizes.LIMIT, sizes.LIMIT])

    def test_ordinary_values_fail_in_both_paths(self):
        for size in (8193, sizes.LIMIT):
            with self.subTest(size=size):
                rows = [(*r[:-1], r[-2]) if r[0] == 0 and r[1] == size else r for r in self.rows]
                with self.assertRaisesRegex(ValueError, "fixed capacity"):
                    sizes.verify(rows, self.plan)

    def test_dropped_or_incomplete_request(self):
        with self.assertRaises(ValueError):
            sizes.verify(self.rows[:-1], self.plan)
        rows = [*self.rows[:-1], (*self.rows[-1][:-1], sizes.LIMIT - 1)]
        with self.assertRaisesRegex(ValueError, "undersized"):
            sizes.verify(rows, self.plan)


class Timing(unittest.TestCase):
    def test_order(self):
        positions = Counter((arm, i % 2, chunks)
                            for i, (_, arm, chunks) in enumerate(compare.plan()))
        self.assertEqual(len(positions), 8)
        self.assertEqual(set(positions.values()), {1})

    def test_pinned(self):
        results = list(compare.verify(HERE / "runs"))
        self.assertEqual(len(results), 16)
        self.assertEqual(sum(row["served"] for row in results), 5184)
        self.assertEqual(sum(row["errors"] for row in results), 0)

    def test_changed_exit(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            first = "1-ordinary"
            shutil.copytree(HERE / "runs" / first, path / first)
            status = path / first / "status"
            status.write_text(f"{1 - int(status.read_text())}\n")
            with self.assertRaisesRegex(ValueError, "changed driver status"):
                next(compare.verify(path))
