import unittest

from .report import HERE, read, replay


class Replay(unittest.TestCase):
    def setUp(self):
        self.timing, self.allocated, self.calls = (read(HERE, k) for k in ("timing", "allocated", "calls"))

    def check(self):
        return replay(self.timing, self.allocated, self.calls)

    def test_complete(self):
        self.assertEqual(len(self.check()), 48)

    def test_missing_watcher(self):
        self.timing = read(HERE, "one_watch")
        self.assertEqual([(r["index"], r["case"], r["arm"], r["copy"]) for r in self.timing if r["watch"] < 2],
                         [(1, "churn", "stock", 1), (5, "short", "stock", 2)])
        with self.assertRaisesRegex(ValueError, "watcher"):
            self.check()

    def test_count_and_clock(self):
        self.timing[0]["client"]["cpu_ns"] += 1
        with self.assertRaisesRegex(ValueError, "client"):
            self.check()
        self.timing[0]["samples"].pop()
        with self.assertRaisesRegex(ValueError, "operations"):
            self.check()

    def test_instrumentation(self):
        self.calls[0]["calls"]["recvfrom"] = [0, 0]
        with self.assertRaisesRegex(ValueError, "trace"):
            self.check()
        self.allocated[0]["calls"] = {}
        with self.assertRaisesRegex(ValueError, "mixed"):
            self.check()

    def test_same_counts_do_not_identify_peeks(self):
        self.calls[0]["calls"]["recvfrom"][0] += 1
        self.assertEqual(len(self.check()), 48)
