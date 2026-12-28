import unittest

from . import report


class Retention(unittest.TestCase):
    def setUp(self):
        self.pins, self.rows = report.base.read(report.HERE / "trials.jsonl")
        self.prior = report.HERE.parent / "growth"
        self.ordinary = self.rows[0]["cycles"]
        self.probe = next(r["cycles"] for r in self.rows if r["server"] == "inline-probe")

    def rejected(self, reason):
        with self.assertRaisesRegex(ValueError, reason):
            report.check(self.pins, self.rows, self.prior)

    def test_complete(self):
        report.check(self.pins, self.rows, self.prior)
        self.assertEqual(len(self.rows), 20)

    def test_original_three_byte_client(self):
        self.pins["client"] = report.base.read(self.prior.parent / "trials.jsonl")[0]["client"]
        self.rejected("different artifacts")

    def test_wrong_fixture(self):
        self.ordinary[1]["body_bytes"] = 3
        self.rejected("different response fixture")

    def test_wait_after_drain(self):
        self.ordinary[-1]["empty_ns"] = 1_999_999_999
        self.rejected("short wait after drain")

    def test_only_last_group_settles(self):
        self.ordinary[0]["empty"] = self.ordinary[-1]["empty"]
        self.rejected("empty checkpoint order")

    def test_no_probe_in_ordinary_timing(self):
        self.ordinary[-1]["empty_collected"] = self.probe[-1]["empty_collected"]
        self.rejected("empty checkpoint order")

    def test_empty_peer_count(self):
        self.ordinary[-1]["empty"]["peers"] = 1
        self.rejected("socket count")

    def test_missing_collected_heap(self):
        del self.probe[-1]["empty_collected"]
        self.rejected("empty checkpoint order")

    def test_still_connected(self):
        self.probe[-1]["empty_collected"] = self.probe[-1]["collected"]
        self.rejected("socket count")

    def test_missing_second_pair_of_full_collections(self):
        last = self.probe[-1]
        last["empty_collected"]["gc"]["collections"][2] = last["empty"]["gc"]["collections"][2] + 1
        self.rejected("missing full collections")

    def test_counters_cannot_reverse_after_drain(self):
        last = self.probe[-1]
        last["empty"]["gc"]["allocated"] = last["drained"]["gc"]["allocated"] - 1
        self.rejected("GC counters fell")

    def test_cgroup_delta(self):
        self.ordinary[0]["cgroup"]["throttled_usec"] = -1
        self.rejected("cgroup counters")
