"""The archived contention runs must not excuse an early or unexplained cutoff."""
from copy import deepcopy
from unittest import TestCase

from .contended import archived, audit, check_last, kind


class Contended(TestCase):
    def setUp(self):
        self.rows = archived()
        self.traced = next(r["row"] for r in self.rows if "row" in r and "clock" in r["row"])

    def reject(self, change, reason):
        row = deepcopy(self.traced)
        change(row)
        with self.assertRaisesRegex(ValueError, reason):
            check_last(row)

    def test_archive(self):
        self.assertEqual(sum(c.total() for c in audit(self.rows).values()), 460)

    def test_early_cutoff(self):
        row = deepcopy(next(r for r in self.rows if kind(r) == "cut off"))
        row["observation"]["eof_ms"] = 900
        with self.assertRaisesRegex(ValueError, "inside the grace"):
            audit([row])

    def test_early_timer(self):
        row = dict(next(r for r in self.rows if kind(r) == "passed"), grace_ms=990)
        with self.assertRaisesRegex(ValueError, "cancelled early"):
            audit([row])

    def test_unknown_failure(self):
        with self.assertRaisesRegex(ValueError, "unexplained"):
            audit([dict(self.rows[0], error="host exited")])

    def test_cancelled_writer_is_not_a_late_report(self):
        self.reject(lambda r: r["writers"][2].update(written=0, cancelled=1), "did not succeed")

    def test_send_after_cancellation(self):
        self.reject(lambda r: r["writers"][2].update(returning=r["clock"]["callback"] + 1), "unordered")

    def test_report_order(self):
        self.reject(lambda r: r["lines"].insert(2, r["lines"].pop(3)), "report order")
