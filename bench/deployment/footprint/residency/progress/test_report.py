"""Deadline, clock, identity and order controls for anonymous measurements."""
from collections import Counter
from unittest import TestCase
from unittest.mock import patch

from . import capture, replay, report


class Archive(TestCase):
    def setUp(self):
        self.rows = report.read(report.HERE / "trials.jsonl")
        self.row = self.rows[0]

    def test_deadlines(self):
        kinds = Counter((kind, previous) for row in self.rows
                        for _, kind, previous in report.decisions(row) if kind != "ontime")
        self.assertEqual(kinds, {("dispatch", False): 12, ("dispatch", True): 18,
                                 ("pending", True): 1, ("entered", False): 7})
        self.assertEqual(replay.TRACE.read_text(), replay.render(self.rows, True))

    def test_partial_wave_counts(self):
        # Maxima alone cannot distinguish 999 on-time replies from zero.
        # Pin the reported totals independently of the wave verdicts.
        self.assertEqual(report.remaining(self.rows), (22414, 22422, 22591, 22595, 34910))
        self.assertEqual(self.row["progress"][1][9], 999)
        marks = replay.render([self.row])
        self.row["progress"][1][9] = 0
        self.assertEqual(replay.render([self.row]), marks)
        self.assertEqual(report.remaining(self.rows)[-1], 35909)

    def test_wrong_origin(self):
        self.row["progress"][0][3] = self.row["wall_ns"]
        self.assertRaisesRegex(ValueError, "common origin", report.bounds, self.row)

    def test_late_entry_presented_as_punctual(self):
        row = next(r for r in self.rows if (r["batch"], r["arm"]) == (5, "limit"))
        row["progress"][14][7:9] = [1000, 1000]
        with self.assertRaisesRegex(ValueError, "maxima disagree"):
            list(report.decisions(row))

    def test_instantaneous_reply(self):
        self.row["wave_ns"][0] = 0
        self.assertRaisesRegex(ValueError, "wave timing", report.bounds, self.row)

    def test_missing_peer(self):
        self.row["end"] -= 1
        self.assertRaisesRegex(ValueError, "clients", report.bounds, self.row)


class Ranks(TestCase):
    # Driver origin is 110 on the parent clock. Interleave handler entries.
    # The request that starts last finishes first. No pairing by array index.
    def setUp(self):
        self.row = dict(sample_times=[0, 2, 99, 131, 133, 134], wall_ns=30)
        self.raw = dict(waves=[[[1, 2, 25], [5, 8, 11]]])
        self.stamps = [-2, -1, 111, 106, 151, 160]
        self.row["sample_times"] = [t + 10 for t in self.row["sample_times"]]
        self.stamps = [t + 10 for t in self.stamps]

    def summarize(self):
        with patch.multiple(capture, PEERS=2, WAVES=1, PERIOD=10):
            capture.summarize(self.row, self.raw, self.stamps)

    def test_uncertain_at_deadline(self):
        self.summarize()
        # Parent bracket 0..2. The second entry is at 12 and the
        # deadline at 10, so a possible offset of 2 includes equality.
        self.assertEqual(self.row["progress"], [[5, 8, 12, -4, 6, 2, 2, 1, 2, 0]])

    def test_inner_rank_excludes_alignment(self):
        # The last entry alone would fit. Both entries after the first
        # checked reply make every offset in the parent bracket impossible.
        self.stamps[2:4] = [128, 126]
        self.assertRaisesRegex(ValueError, "common monotonic", self.summarize)

    def test_incomplete_sweep(self):
        self.stamps.pop()
        self.assertRaisesRegex(ValueError, "GET count", self.summarize)

    def test_sweep_during_trial(self):
        self.stamps[-1] = 129
        self.assertRaisesRegex(ValueError, "sweep boundaries", self.summarize)
