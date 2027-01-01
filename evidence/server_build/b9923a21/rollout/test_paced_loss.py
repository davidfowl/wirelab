"""Replay controller loss and reject incomplete evidence even with balanced totals."""
import gzip
from hashlib import sha256
import json
from pathlib import Path
from unittest import TestCase

from bench.soak import paced
from bench.soak.origin import demand
from . import paced_loss

HERE = Path(__file__).parent


class PacedLossTests(TestCase):
    def setUp(self):
        self.raw = gzip.decompress((HERE / "steady.json.gz").read_bytes())
        self.rows = json.loads(self.raw)

    def test_recorded_switches(self):
        self.assertEqual(sha256(self.raw).hexdigest(),
                         "bcd3722d11d75a35474e20d1122753bf8344051c237daa06afa1c5256adf9a78")
        self.assertEqual([r["observer"] for r in self.rows], ["4151503017fba9b1d268b1c21ea25ff3bff4e685"] * 2)
        self.assertEqual(paced_loss.validate(self.rows), (HERE / "steady.trace").read_text())
        with self.assertRaises(ValueError):
            paced_loss.validate(self.rows[:1])

    def test_observer_identity(self):
        self.rows[1]["observer"] = "a" * 40
        with self.assertRaisesRegex(ValueError, "observer"):
            paced_loss.validate(self.rows)
        del self.rows[0]["observer"]
        with self.assertRaisesRegex(ValueError, "observer"):
            paced_loss.validate(self.rows)

    def test_integer_observations(self):
        self.rows[0]["step"]["observed"] += 0.5
        with self.assertRaisesRegex(ValueError, "observed"):
            paced_loss.validate(self.rows)

    def test_slow_rollback_turns_were_due_before_the_switch(self):
        row = self.rows[1]
        turns = ((ordinal * paced.SECOND // row["offers"]["rate"], end)
                 for lane in row["offers"]["lanes"] for ordinal, _, _, end in lane["turns"])
        due = [start for start, end in turns if end - start > demand.TAIL_NS]
        self.assertEqual(len(due), 18)
        self.assertLess(max(due), row["step"]["reload"])

    def test_balanced_total_wrong_origin(self):
        old, new = self.rows[0]["outcomes"]
        old["Completed"] -= 1
        new["Completed"] += 1
        with self.assertRaisesRegex(ValueError, "completion"):
            paced_loss.validate(self.rows)

    def test_wrong_percentile(self):
        self.rows[0]["offers"]["due_to_check_p99_ns"] -= 1
        with self.assertRaisesRegex(ValueError, "reproduce"):
            paced_loss.validate(self.rows)

    def test_missing_probe(self):
        row = self.rows[0]
        row["attempts"] = [line for line in row["attempts"] if " -1 " not in line]
        with self.assertRaisesRegex(ValueError, "missing probe"):
            paced_loss.routes(row)

    def test_each_lane_must_finish_in_the_fixed_interval(self):
        row = self.rows[0]
        offers, step = row["offers"], row["step"]
        routed = paced_loss.routes(row)
        cutoff = step["takeover"] + paced_loss.OBSERVE
        for turn in offers["lanes"][0]["turns"]:
            _, outcome, begin, end = turn
            if outcome == "checked" and step["takeover"] <= begin and end <= cutoff:
                turn[3] = cutoff + 1
        with self.assertRaisesRegex(ValueError, "lane progress"):
            paced_loss.progress(offers, step, routed)

    def test_short_observation(self):
        row = self.rows[1]
        step = row["step"]
        step["observed"] = step["takeover"] + paced_loss.OBSERVE - 1
        with self.assertRaisesRegex(ValueError, "switch interval"):
            paced_loss.progress(row["offers"], step, paced_loss.routes(row))

    def test_duplicate_instead_of_a_reply(self):
        row = self.rows[1]
        row["attempts"][1] = row["attempts"][0]
        with self.assertRaisesRegex(ValueError, "duplicate"):
            paced_loss.routes(row)

    def test_worker_and_origin_must_agree(self):
        row = self.rows[0]
        row["attempts"][0] = row["workers"][2] + " " + row["attempts"][0].split(" ", 1)[1]
        with self.assertRaisesRegex(ValueError, "wrong worker"):
            paced_loss.routes(row)
