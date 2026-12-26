"""Regression checks on the saved samples, with negative controls."""
from pathlib import Path
import unittest

from .report import heap, pool, read, savings
from .run import CASES, HEAP, POOL, SIZES

HERE = Path(__file__).resolve().parent


class LiveTests(unittest.TestCase):
    def test_recording(self):
        live = heap(read(HERE / "heap.csv", HEAP))
        expected = {"fixed3": 80, "fixed4096": 4168, "fixed8140": 8216}
        for n in SIZES:
            for case in CASES:
                saved = expected.get(case, 0)
                self.assertEqual(savings(live, case, n, "control"), 0)
                self.assertEqual(savings(live, case, n, "direct"), saved - 16)
                self.assertEqual(savings(live, case, n, "reuse"), saved)
                self.assertEqual(savings(live, case, n, "reuse", 1), 0)
        self.assertTrue(all(v[0] == 0 for k, v in live.items() if k[1] == 0))

    def test_pool(self):
        for case, n, _, rents, capacity, held, _ in pool(read(HERE / "pool.csv", POOL)):
            self.assertEqual(rents, n * (3 if case == "chunked3" else 2))
            self.assertEqual(capacity, 8192 * rents)
            self.assertEqual(held, capacity)

    def test_missing_or_changed_heap_observation(self):
        rows = read(HERE / "heap.csv", HEAP)
        for bad in (rows[:-1], rows + rows[:1], rows[::-1]):
            with self.assertRaises(ValueError):
                heap(bad)
        for column, value in (("position", "1"), ("build", "reuse"), ("phase", "ready"),
                              ("index", "2"), ("heap", "1"), ("managed", "nan")):
            bad = rows[1].copy()
            bad[HEAP.index(column)] = value
            with self.subTest(column=column), self.assertRaises(ValueError):
                heap([rows[0], bad, *rows[2:]])

    def test_inconsistent_pool_observation(self):
        rows = read(HERE / "pool.csv", POOL)
        for column, value in (("n", "257"), ("rented", "0"), ("held", "0"), ("repeated_ids", "-1")):
            bad = rows[0].copy()
            bad[POOL.index(column)] = value
            with self.subTest(column=column), self.assertRaises(ValueError):
                list(pool([bad, *rows[1:]]))
