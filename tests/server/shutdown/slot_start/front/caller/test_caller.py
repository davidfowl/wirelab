from copy import deepcopy
import unittest

from .replay import HERE, check, decisions, read


class Caller(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.first = read(HERE / "first.jsonl.gz")

    def test_both_series(self):
        review = read(HERE / "review.jsonl.gz")
        self.assertNotEqual(review[0]["batches"], self.first[0]["batches"])
        for records in (self.first, review):
            groups = check(records)
            votes = decisions(groups)
            self.assertEqual(len(groups), 74)
            for n in (1, 128):
                for placement in ("overlap", "separate"):
                    self.assertEqual(sum(votes[n, placement, "reply", result]
                                         for result in ("lower", "higher", "unclear")), 6)
            self.assertTrue(any(t["reply"] < t["returned"] for _, ts in groups for t in ts))
            self.assertTrue(any(t["overrun"] for _, ts in groups for t in ts))

    def setUp(self):
        self.records = deepcopy(self.first)
        self.batch = self.records[0]["batches"][0]

    def test_missed_hop(self):
        # A clock that starts at invocation loses the delay while the reply
        # and all the library's internal marks stay the same.
        sample = self.batch["samples"][0]
        names = self.batch["columns"]
        sample[names.index("entry")] = sample[names.index("invoke")]
        with self.assertRaisesRegex(ValueError, "delay"):
            check(self.records)

    def test_call_outside_launch(self):
        values = self.batch["warm"][0][0]
        names = self.batch["columns"]
        values[names.index("finish")] = values[names.index("returned")] + 1
        with self.assertRaisesRegex(ValueError, "caller order"):
            check(self.records)

    def test_copy_warmup(self):
        self.batch["warm"][2] = self.batch["warm"][1]
        with self.assertRaisesRegex(ValueError, "duplicate"):
            check(self.records)

    def test_reader_overrun_is_not_the_bracket(self):
        self.batch["counters"][2][2] = 10**15
        with self.assertRaisesRegex(ValueError, "reader"):
            check(self.records)

    def test_mode(self):
        self.batch["caller"] = "worker"
        with self.assertRaisesRegex(ValueError, "caller"):
            check(self.records)

    def test_missing_process(self):
        with self.assertRaises(ValueError):
            check(self.records[:-1])

    def test_changed_library(self):
        self.records[1]["hashes"]["Http11.dll"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "build"):
            check(self.records)

    def test_consistent_substitution_is_not_detected(self):
        for record in self.records:
            record["hashes"]["Http11.dll"] = "0" * 64
        check(self.records)
