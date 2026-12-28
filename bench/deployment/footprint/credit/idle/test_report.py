"""Controls for idle checkpoints, host identity and event accounting."""
from copy import deepcopy
from unittest import TestCase

from .report import HERE, SECOND, check, pool_delta, read


class Recovery(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pool = read(HERE / "pool.jsonl", True)
        cls.rows = read(HERE / "trials.jsonl", False)

    def test_order(self):
        for rows, diagnostic in [(self.rows, False), (self.pool, True)]:
            self.assertEqual(len(check(rows, diagnostic)), 16)
            self.assertEqual([r["encoding"] for r in rows], ["fixed", "chunked", "chunked", "fixed"])
        with self.assertRaisesRegex(ValueError, "observer"):
            check(self.pool, False)
        with self.assertRaisesRegex(ValueError, "builds"):
            read(HERE / "trials.jsonl", True)

    def test_idle(self):
        for index, seconds in enumerate((1, 5, 15), 1):
            rows = deepcopy(self.rows)
            rows[0]["idle"][index][-1] = seconds * SECOND - 1
            with self.assertRaisesRegex(ValueError, "idle order"):
                check(rows, False)
        rows = deepcopy(self.rows)
        rows[0]["samples"]["last"]["free"] -= 1
        with self.assertRaisesRegex(ValueError, "balance"):
            check(rows, False)
        rows = deepcopy(self.rows)
        rows[0]["samples"]["middle"]["handlers"] += 1
        with self.assertRaisesRegex(ValueError, "handler count"):
            check(rows, False)

    def test_ledger(self):
        rows = deepcopy(self.pool)
        rows[0]["waves"][2]["held"]["pool"]["returned"] -= 1
        with self.assertRaisesRegex(ValueError, "unbalanced"):
            check(rows, True)
        rows = deepcopy(self.pool)
        rows[0]["samples"]["last"]["pool"]["rented"] -= 1
        with self.assertRaisesRegex(ValueError, "pool counters"):
            check(rows, True)

    def test_fresh_volume_cannot_exceed_rentals(self):
        def point(rented, fresh):
            return dict(pool=dict(rented=rented, allocated=fresh, returned=rented, dropped=0, trimmed=0))
        wave = dict(initial=point(10, 3), quiet=point(12, 4))
        self.assertEqual(pool_delta(wave), (2, 1, 1, 0, 0))
        # Both cumulative readings look possible in isolation.
        wave["quiet"] = point(12, 6)
        with self.assertRaisesRegex(ValueError, "rental volume"):
            pool_delta(wave)
