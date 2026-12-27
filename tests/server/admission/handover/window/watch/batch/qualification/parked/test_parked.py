"""Conserve every loss and failed deadline, including the first interrupted run."""
from copy import deepcopy
import unittest

from . import check


class Parked(unittest.TestCase):
    def test_failed_qualification(self):
        self.assertEqual(check.review(check.HERE), [
            ((1, "return", "wide"), "missing or unordered clock"),
            ((1, "crowded", "wide"), "a silent close"),
            ((1, "cost", "wide"), "a silent close"),
            ("bursts-aborted", "incomplete schedule"),
            (("bursts-aborted", 16, 3), "admission deadline"),
        ])
        rows = check.read(check.HERE / "wide-controls.jsonl")
        missed = [r for r in rows if r.get("lost")]
        self.assertEqual([(r["case"], r["lost"]) for r in missed], [("crowded", 1), ("cost", 1)])
        [wave] = [w for r in rows for w in r.get("waves", []) if w.get("target_ns", w["sent_ns"]) < w["sent_ns"]]
        self.assertLess(wave["target_ns"], wave["reuse_send_ns"])
        self.assertLess(wave["reuse_reply_ns"], wave["sent_ns"])

    def test_threshold_and_reuse(self):
        row = check.read(check.HERE / "bursts.jsonl")[3]
        self.assertEqual((row["slots"], row["waiting"]), (16, 3))
        late = deepcopy(row)
        last = late["stamps"][-1]
        last[2] = last[0] + 1_000_000_000
        with self.assertRaisesRegex(ValueError, "admission deadline"):
            check.sockets(late, 16, 3)
        row["reused"] -= 1
        with self.assertRaisesRegex(ValueError, "missing survivor"):
            check.sockets(row, 16, 3)
