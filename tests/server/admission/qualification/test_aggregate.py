import json
from pathlib import Path
import unittest

from .aggregate import OWNERS, STAGES, validate


class Aggregate(unittest.TestCase):
    def setUp(self):
        self.rows = [
            dict(stage=stage, free=free, queues=queues, accepted=accepted,
                 sockets=6 + peers - int(i > 1), fds=14, peak_kib=4096, rss_kib=4096)
            for i, ((stage, free, queues, peers), accepted) in enumerate(zip(STAGES, OWNERS, strict=True))
        ]
        validate("blood", self.rows)

    def test_faults(self):
        for i, field, value in ((2, "free", 4), (3, "free", 0), (3, "queues", [1, 0]),
                                (5, "accepted", [1, 2]), (6, "fds", 513),
                                (7, "sockets", 6), (7, "peak_kib", 8192),
                                (8, "peak_kib", 48 * 1024 + 1)):
            with self.subTest(i=i, field=field), self.assertRaises(ValueError):
                rows = self.rows.copy()
                rows[i] = dict(rows[i], **{field: value})
                validate("blood", rows)
        with self.assertRaises(ValueError):
            validate("blood", self.rows[:-1])

    def test_balanced_wrong_charge_is_invisible(self):
        # Same owners, wrong charge assigned to B and Cq. No per-peer meter.
        self.rows[3]["free"] = 8 - sum([3, 2, 2])
        validate("blood", self.rows)

    def test_original_falling_kernel_samples_still_fail(self):
        source = Path(__file__).with_name("results") / "rattle-8fbdc5b.jsonl"
        trials = [json.loads(line) for line in source.read_text().splitlines()]
        self.assertEqual(len(trials), 3)
        for result in trials:
            self.assertFalse(result["passed"])
            with self.assertRaisesRegex(ValueError, "joined RSS"):
                validate("rattle", result["samples"])

    def test_separate_observed_peak(self):
        for row in self.rows:
            row.update(observed_peak_kib=4096, settling_kib=[])
        self.rows[1]["peak_kib"] = 4200
        self.rows[1]["settling_kib"] = [[4100, 4300]]
        for row in self.rows[1:]:
            row["observed_peak_kib"] = 4300
        validate("blood", self.rows)
        for field, value in (("observed_peak_kib", 4096), ("observed_peak_kib", 4500),
                             ("settling_kib", [[4096, 49153]]), ("peak_kib", 49153)):
            with self.subTest(field=field, value=value), self.assertRaisesRegex(ValueError, "joined RSS"):
                rows = self.rows.copy()
                rows[2] = dict(rows[2], **{field: value})
                validate("blood", rows)
        # A correct running maximum that exceeds the cap must still fail,
        # even if every later kernel reading returns to normal.
        for over in (dict(settling_kib=[[49153, 49153]]), dict(peak_kib=49153)):
            with self.assertRaisesRegex(ValueError, "joined RSS"):
                rows = [dict(r, observed_peak_kib=49153) if i >= 2 else r
                        for i, r in enumerate(self.rows)]
                rows[2].update(over)
                validate("blood", rows)
        missing = self.rows.copy()
        missing[4] = self.rows[4].copy()
        del missing[4]["settling_kib"]
        with self.assertRaisesRegex(ValueError, "missing settling samples"):
            validate("blood", missing)
        del self.rows[-1]["observed_peak_kib"]
        with self.assertRaisesRegex(ValueError, "reuse RSS"):
            validate("blood", self.rows)
