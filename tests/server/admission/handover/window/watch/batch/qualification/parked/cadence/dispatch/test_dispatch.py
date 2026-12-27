from hashlib import sha256
import unittest

from tests.server.admission.handover.window.watch.boundary import function
from ..build import ROOT, candidate, patch
from .build import dispatch
from .replay import HERE, read, review, verify
from .run import WINDOW


class Dispatch(unittest.TestCase):
    def test_local_change(self):
        base = candidate(patch((ROOT / "src/blood/room.blood").read_text(), wide=True))
        actual = dispatch(base)
        self.assertEqual(sha256(actual.encode()).hexdigest(),
                         "eb81db33dccdb3bac6097ea394b6d1b63e44e8805ebf58275d2c8fc953e9e3a2")
        for name in ("make_room", "give_up", "retirement_budget", "longest", "call", "put_back", "following_scan"):
            self.assertEqual(function(base, name), function(actual, name))

    def test_replay(self):
        groups, checks, failures = review(HERE)
        self.assertEqual(failures, [])
        self.assertEqual((len(groups), len(checks)), (15, 26))
        self.assertTrue(all(len(rows) == 4 for rows in groups.values()))
        self.assertEqual({r["policy"]: r["sha256"] for rows in groups.values() for r in rows}, {
            "direct": "dad15eb4ea1af7227b1ede3c5ced3cbd5bacbefae4e047ab30dc7e5d61066f00",
            "guarded": "a015c442199fcce2076ee5660f38feff9f633d737bcb2322860b7f9811e02417",
            "single": "ae92443206abdd0ae35fbba72027ae73f282bf56901f353448a7255428077a5f",
        })
        costs = [r["admission"] for r in checks if r["case"] == "cost"]
        self.assertEqual((costs[1]["p99_ms"], costs[1]["max_ms"]), (1109.76, 1212.46))
        self.assertTrue(all(r["waiter_ms"] > 1000 for r in checks if r["case"] == "split"))

    def test_suffix_before_third_reply(self):
        row = read(HERE / "bursts.jsonl")[4]
        row["suffix"][0][0] = row["stamps"][2][2] - 1
        with self.assertRaisesRegex(ValueError, "clock"):
            verify(row, (0, 16, 3, "partial", "direct"), {})

    def test_suffix_after_first_reply(self):
        row = read(HERE / "repeat.jsonl")[7]
        row["suffix"][1][1] = row["stamps"][0][2] + 1
        with self.assertRaisesRegex(ValueError, "clock"):
            verify(row, (0, 16, 3, "silent", "direct"), {})

    def test_missing_reuse(self):
        row = read(HERE / "bursts.jsonl")[4]
        row["reused"] -= 1
        with self.assertRaisesRegex(ValueError, "survivor"):
            verify(row, (0, 16, 3, "partial", "direct"), {})

    def test_exact_deadline(self):
        row = read(HERE / "bursts.jsonl")[10]
        last = row["stamps"][-1]
        last[2] = last[0] + WINDOW
        self.assertEqual(verify(row, (0, 8, 8, "whole", "direct"), {}), [7])

    def test_announcement(self):
        row = read(HERE / "bursts.jsonl")[1]
        del row["stamps"]
        row["error"] = "ValueError: unexpected announced close"
        self.assertEqual(verify(row, (0, 16, 3, "whole", "direct"), {}), row["error"])
