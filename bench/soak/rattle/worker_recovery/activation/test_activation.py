"""Keep cold verdicts, order, adapter identities and capacity checks separate."""
import unittest

from .replay import HERE, records, review

PINS = {
    "ordinary": "381c55a07616e2c84168de3507d9e534f77a713acfbe5017b228dad88a15baf2",
    "idle": "6ef123e5ea60eb128fced5f86fc4c677c403bed1d46aa117543117b4d5ff23e7",
    "hold": "b1e8f7b626c18bbdc3195b5695f193ff110b29f423165834e722f566d1620f0d",
}


class Activation(unittest.TestCase):
    def setUp(self):
        self.rows = records(HERE / "first.jsonl")

    def test_archives(self):
        for reverse, name in [(False, "first"), (True, "review")]:
            builds, trials = review(records(HERE / f"{name}.jsonl"), reverse)
            self.assertEqual(builds, PINS)
            self.assertEqual(len(trials), 6)

    def test_reversal(self):
        with self.assertRaisesRegex(ValueError, "wrong order"):
            review(self.rows, True)

    def test_arm(self):
        self.rows[2]["samples"][0]["build"] = "ordinary"
        with self.assertRaisesRegex(ValueError, "arm"):
            review(self.rows, False)

    def test_control_substitution(self):
        self.rows[2]["attempt"]["sha256"] = PINS["hold"]
        with self.assertRaisesRegex(ValueError, "executable"):
            review(self.rows, False)

    def test_leader(self):
        self.rows[0]["leaders"][1][1] = 64
        with self.assertRaisesRegex(ValueError, "leader"):
            review(self.rows, False)

    def test_invisible_leader_change(self):
        # Aggregate records preserve a leader index per wave but no timeline.
        expected = review(self.rows, False)
        self.rows[0]["leaders"][1][1] ^= 1
        self.assertEqual(review(self.rows, False), expected)

    def test_wire_bytes(self):
        self.rows[2]["cuts"][-1]["tasks"][0][0] += 1
        with self.assertRaisesRegex(ValueError, "wire bytes"):
            review(self.rows, False)

    def test_peak(self):
        self.rows[1]["attempt"]["over_peak"] ^= 1
        with self.assertRaisesRegex(ValueError, "lost sampled excess"):
            review(self.rows, False)

    def test_erase_growth(self):
        row = self.rows[-1]
        row["attempt"]["misses"] = 0
        row["reasons"].clear()
        with self.assertRaisesRegex(ValueError, "missing driver miss"):
            review(self.rows, False)

    def test_near_limit(self):
        rows = records(HERE / "review.jsonl")
        _, trials = review(rows, True)
        self.assertEqual(trials[0]["growth"], 10.0)
        self.assertEqual(trials[0]["misses"], 0)
        # One extra resident page in the final quiet observation changes
        # the raw verdict even though the earlier 9.977% displays as 10%.
        row = rows[1]
        row["cuts"][-1]["rss"] += 4
        row["samples"][-1]["quiet_kib"] += 4
        row["samples"][-1]["high_kib"] += 4
        with self.assertRaisesRegex(ValueError, "missing driver miss"):
            review(rows, True)
