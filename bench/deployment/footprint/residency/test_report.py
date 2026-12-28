"""Negative controls for empty-listener measurements."""
import unittest

from . import report


class Replay(unittest.TestCase):
    def setUp(self):
        self.pins, self.rows = report.base.read(report.HERE / "trials.jsonl")
        self.group = self.rows[2]["cycles"][-1]

    def check(self):
        report.check(self.pins, self.rows)

    def test_complete(self):
        self.check()

    def test_premature_collection(self):
        self.group["collected"] = self.group["after_gc"]
        self.assertRaisesRegex(ValueError, "early forced collection", self.check)

    def test_one_peer_left(self):
        self.group["settled"]["peers"] = 1
        self.assertRaisesRegex(ValueError, "socket count", self.check)

    def test_no_measured_allocations(self):
        self.group["end"]["gc"]["allocated"] = self.group["warm"]["gc"]["allocated"]
        self.assertRaisesRegex(ValueError, "no allocation", self.check)

    def test_missing_collection(self):
        self.group["after_gc"]["gc"]["collections"] = self.group["settled"]["gc"]["collections"]
        self.assertRaisesRegex(ValueError, "missing full collections", self.check)

    def test_copied_map(self):
        self.rows[1]["maps"][-1] = self.rows[1]["maps"][0]
        self.assertRaisesRegex(ValueError, "mapping discrepancy", self.check)

    def test_short_wait(self):
        self.group["extra_ns"] = report.run.EXTRA_SECONDS * 10**9 - 1
        self.assertRaisesRegex(ValueError, "short extra wait", self.check)

    def test_mislabelled_host(self):
        self.rows[2]["binary"] = self.pins["stock/Store"]
        self.assertRaisesRegex(ValueError, "host", self.check)
