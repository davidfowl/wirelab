from copy import deepcopy
from itertools import pairwise
from unittest import TestCase

from .report import HERE, check, read


class Credit(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = read(HERE / "trials.jsonl")

    def test_rotation(self):
        self.assertEqual(len(check(self.rows)), 64)
        orders = []
        for batch in range(1, 5):
            order = [(row["size"], row["encoding"]) for row in self.rows if row["batch"] == batch]
            self.assertEqual(len(set(order)), 4)
            orders.append(order)
        self.assertEqual(len({pair for order in orders for pair in pairwise(order)}), 12)
        self.assertTrue(all(len(set(position)) == 4 for position in zip(*orders, strict=True)))

    def test_changed_wave(self):
        for label, edit in [
            ("credit released early", lambda w: w["marks"][9].__setitem__(1, 1)),
            ("extra request admitted", lambda w: w["marks"][10].__setitem__(1, 100)),
            ("lost reply", lambda w: w["marks"][12].__setitem__(1, 7)),
            ("missing interval", lambda w: w["quiet"].update(wall_ns=w["returned"]["wall_ns"] + 1)),
            ("heap missing", lambda w: w["quiet"].update(heap=0)),
            ("counter reset", lambda w: w["held"].update(allocated=0)),
            ("reversed CPU", lambda w: w["held"].update(cpu_ns=1)),
            ("skipped handler", lambda w: w["held"].update(handlers=7)),
            ("sampling too early", lambda w: w["heads"].update(free=1)),
        ]:
            rows = deepcopy(self.rows)
            edit(rows[0]["waves"][0])
            with self.subTest(label=label), self.assertRaises(ValueError):
                check(rows)

    def test_missing_or_repeated_process(self):
        with self.assertRaises(ValueError):
            check(self.rows[:-1])
        rows = deepcopy(self.rows)
        same = [r for r in rows if r["size"] == rows[0]["size"] and r["encoding"] == rows[0]["encoding"]]
        same[1]["waves"] = same[0]["waves"]
        with self.assertRaisesRegex(ValueError, "duplicate"):
            check(rows)

    def test_lifetime(self):
        rows = read(HERE / "lifetime.jsonl")
        self.assertEqual(len(check(rows, diagnostic=True)), 64)
        with self.assertRaisesRegex(ValueError, "mode"):
            check(rows)
        for field in ("tracked", "gen2_after", "free"):
            changed = deepcopy(rows)
            changed[0]["lifetime"][field] = 0
            with self.subTest(field=field), self.assertRaises(ValueError):
                check(changed, diagnostic=True)
        # Survival is an experimental result, never an input condition.
        rows[0]["lifetime"].update(before=32, after=32)
        check(rows, diagnostic=True)
