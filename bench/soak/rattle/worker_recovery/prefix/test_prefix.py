"""Control mutations for the two-slot measurement."""
from unittest import TestCase

from . import replay
from .capture import credit
from ..room.eight.refund.parked import replay as parked


class Prefix(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pins = replay.pins()
        cls.rows = replay.records("prefix.csv", replay.HEADER)
        cls.sizes = replay.records("sizes.csv", ("chunked", "length", *replay.ARMS))

    def test_ledger(self):
        self.assertEqual(len(self.rows), 56)
        replay.ledger(self.rows)

    def test_projected_returns(self):
        proof = replay.projection()
        replay.check_projection(self.rows, proof)
        for i, value in [(1, (1, 0, 0)), (2, (1, 0, 1))]:
            wrong = proof.copy()
            wrong[i] = value
            with self.subTest(lane=i), self.assertRaisesRegex(ValueError, "Lean returns"):
                replay.check_projection(self.rows, wrong)

    def test_controlled_counter_faults(self):
        for event, field in (("park", "taken"), ("park", "hits"), ("promote", "free"),
                             ("finish", "idle"), ("finish", "given"), ("finish", "saved")):
            rows = [row.copy() for row in self.rows]
            row = next(r for r in rows if r[:4] == ["two", "4", "1", event])
            i = replay.HEADER.index(field)
            row[i] = str(int(row[i]) + (replay.LIMIT if field == "free" else 1))
            with self.subTest(event=event, field=field), self.assertRaisesRegex(
                    ValueError, "counter or credit"):
                replay.ledger(rows)

    def test_order(self):
        rows = self.rows.copy()
        rows[-1], rows[-2] = rows[-2], rows[-1]
        with self.assertRaises(ValueError):
            replay.ledger(rows)
        with self.assertRaises(ValueError):
            replay.ledger(self.rows[:-1])

    def test_sizes(self):
        self.assertEqual(len(self.sizes), 48)
        replay.sizes(self.sizes)
        for mode, size in (("0", "8193"), ("1", "8193"), ("1", "258048"), ("1", "258049")):
            rows = [row.copy() for row in self.sizes]
            row = next(r for r in rows if r[:2] == [mode, size])
            row[2:] = [str(int(row[2]) + 1)] * 2
            with self.subTest(mode=mode, size=size), self.assertRaisesRegex(ValueError, "owned capacity"):
                replay.sizes(rows)

    def test_small_capacity_is_a_range(self):
        rows = [row.copy() for row in self.sizes]
        row = next(r for r in rows if r[:2] == ["1", "8191"])
        row[2:] = ["8191", "8191"] if row[2] != "8191" else ["8192", "8192"]
        replay.sizes(rows)

    def test_resume_and_credit(self):
        proof = parked.projected()
        for name, pin in self.pins.items():
            rows = parked.records(replay.HERE / f"{name}-credit.jsonl")
            self.assertEqual([(r["workers"], r["first"]) for r in rows],
                             [(4, "fixed"), (4, "chunks"), (1, "fixed"), (1, "chunks")])
            for r in rows:
                credit.check(r)
                self.assertEqual((r["name"], r["hashes"]), ("Rattle", [pin]))
                offset = 4 if r["first"] == "fixed" else 6
                self.assertEqual(r["free"], proof[:4] + [proof[3]] + proof[offset:offset+2])

    def test_turnover_miss(self):
        rows = replay.room.verify(*replay.room.data(replay.HERE / "turnover"),
                                  *self.pins.values(), eight=True)
        self.assertEqual(len(rows), 20)
        self.assertEqual(sum(r["served"] for r in rows), 6480)
        self.assertEqual(sum(r["errors"] for r in rows), 0)
        self.assertEqual([r["start"] for r in rows if r["cold_miss"]], [12])
        self.assertFalse(any(r["over_plan"] or r["over64"] for r in rows))

    def test_held(self):
        rows = list(replay.compare.verify(replay.HERE / "held", self.pins, replay.ARMS))
        self.assertEqual(len(rows), 16)
        self.assertEqual(sum(r["served"] for r in rows), 5184)
        self.assertEqual(sum(r["gets"] for r in rows), 2880)
        self.assertEqual(sum(r["errors"] for r in rows), 0)
        self.assertFalse(any(r["cold_miss"] or r["over_plan"] or r["over64"] for r in rows))

    def test_original_64_worker_workloads(self):
        from . import extra

        trials = extra.verify()
        self.assertEqual(len(trials), 18)
        self.assertEqual(sum(r["errors"] for r in trials), 0)
        for arm in extra.BUILDS:
            rows = [r for r in trials if r["build"] == arm]
            self.assertEqual(sum(bool(r["misses"]) for r in rows if r["work"] == "tiny"), 1)
            self.assertEqual(sum(bool(r["misses"]) for r in rows if r["work"] == "partial"), 2)
        self.assertFalse(any(r["misses"] or r["over"] for r in trials
                             if r["work"] == "mixed" and r["build"] == "two"))
        self.assertEqual([r["over"] for r in trials if r["work"] == "mixed"], [1, 0, 0, 0, 0, 1])
        self.assertEqual([r["misses"] for r in trials if r["work"] == "mixed"], [2, 1, 0, 0, 1, 2])
        self.assertEqual([sum(r[k] for r in trials) for k in ("served", "refused", "cut", "reset")],
                         [76210, 732, 360, 6938])
