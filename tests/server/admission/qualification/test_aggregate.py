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
