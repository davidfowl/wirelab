"""Reject a control substituted for a candidate without changing any earlier gate."""
import csv
from unittest import TestCase

from . import check
from ..room.eight.refund.parked import replay


def table(name, header):
    with (check.HERE / name).open() as stream:
        rows = csv.reader(stream)
        if tuple(next(rows)) != header:
            raise ValueError("CSV header")
        return list(rows)


class Compact(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pins = check.pins()
        cls.rows = table("sizes.csv", ("chunked", "length", *check.ARMS))
        cls.partial = table("partial.csv", check.paused.FIELDS)

    def test_original_workload(self):
        with (check.HERE / "standard.csv").open() as stream:
            self.assertEqual(next(stream).split(), ["#", "sha256",
                             check.paused.archive_pins()["ordinary"], self.pins["compact"]])
            rows = csv.reader(stream)
            self.assertEqual(tuple(next(rows)), check.capacity.HEADER)
            check.capacity.verify(rows)

    def test_boundaries(self):
        self.assertEqual(len(self.rows), 48)
        self.assertLessEqual(4 * len(check.LENGTHS), 100)
        check.check_sizes(self.rows)

    def test_must_improve_the_control(self):
        for kind, length in [("0", "8193"), ("1", "131073"), ("1", "258048")]:
            changed = [[mode, n, old, old if (mode, n) == (kind, length) else new]
                       for mode, n, old, new in self.rows]
            with self.subTest(mode=kind, length=length), self.assertRaisesRegex(ValueError, "stage mismatch"):
                check.check_sizes(changed)

    def test_parked_order(self):
        proof = replay.projected()
        rows = replay.records(check.HERE / "credit.jsonl")
        self.assertEqual([(r["workers"], r["first"]) for r in rows],
                         [(4, "fixed"), (4, "chunks"), (1, "fixed"), (1, "chunks")])
        for r in rows:
            check.credit.check(r)
            self.assertEqual((r["name"], r["hashes"]), ("Rattle", [self.pins["compact"]]))
            offset = 4 if r["first"] == "fixed" else 6
            self.assertEqual(r["free"], proof[:4] + [proof[3]] + proof[offset:offset+2])

    def test_partial_requests(self):
        self.assertEqual(len(self.partial), 118)
        check.verify_partial(self.partial, self.pins)
        fewer = [r for r in self.partial if r[3] != "8193"]
        with self.assertRaisesRegex(ValueError, "stage or pin"):
            check.verify_partial(fewer, self.pins)

    def test_balanced_charge_still_cannot_certify_allocator_activity(self):
        changed = [r.copy() for r in self.partial]
        for row in changed:
            if row[0] == "compact":
                row[5] = "1000"
        check.verify_partial(changed, self.pins)
        changed[0][4] = str(check.credit.CAPACITY)
        with self.assertRaisesRegex(ValueError, "partial credit"):
            check.verify_partial(changed, self.pins)

    def test_turnover(self):
        rows = check.room.verify(*check.room.data(check.HERE / "turnover"),
                                 *self.pins.values(), eight=True)
        self.assertEqual(len(rows), 20)
        self.assertEqual(sum(r["served"] for r in rows), 6480)
        self.assertEqual(sum(r["errors"] for r in rows), 0)
        self.assertEqual([r["start"] for r in rows if r["cold_miss"]], [3, 6, 14])
        self.assertEqual([r["start"] for r in rows if r["over_plan"]], [0, 3, 14])
        self.assertFalse(any(r["over64"] for r in rows))

    def test_held(self):
        rows = list(check.compare.verify(check.HERE / "held", self.pins, check.ARMS))
        self.assertEqual(len(rows), 16)
        self.assertEqual(sum(r["served"] for r in rows), 5184)
        self.assertEqual(sum(r["gets"] for r in rows), 2880)
        self.assertEqual(sum(r["errors"] for r in rows), 0)
