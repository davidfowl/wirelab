"""Replay archived evidence, including failed portable schedules."""
from collections import Counter
import json
import unittest

from .replay import HERE, MS, LATE, crossing, replay, sample, validate


def rows(name):
    return [json.loads(line) for line in (HERE / name).read_text().splitlines()]


class ReaderClockTests(unittest.TestCase):
    def test_complete_matrix(self):
        expected = {(round_id, cpu, busy) for round_id in range(1, 4)
                    for cpu, busy in ((1, False), (0, False), (0, True))}
        for name in ("plain.jsonl", "trials.jsonl"):
            records = rows(name)
            holds = ("none", "observer", "server") if name == "trials.jsonl" else ("none",)
            self.assertCountEqual([(r["pair"], r["server_cpu"], r["busy"], r.get("hold", "none"))
                                   for r in records], [(*key, hold) for key in expected for hold in holds])
            for row in records:
                self.assertEqual(row["cpu"], 0)
                if "host" in row:
                    self.assertEqual(row["host"]["delay_ms"], 400 if row["hold"] == "server" else 0)
                else:
                    self.assertTrue(row["verdict"]["restart"])
                    self.assertNotIn("error", row["verdict"])

    def test_keep_grace_misses_separate(self):
        for name, count, failure in (("pilot.jsonl", 2, "inconclusive"),
                                     ("trials.jsonl", 9, "late host read observation")):
            self.assertEqual(replay(HERE / name), Counter({
                ("none", "pass"): count - 1,
                ("none", "grace / " + failure): 1,
                ("observer", "observer after EOF"): count,
                ("server", "late timer delivery"): count,
            }))

    def test_verdict_does_not_trust_the_control_label(self):
        row = rows("trials.jsonl")[1]
        row["hold"] = "server"
        self.assertEqual(validate(row), "observer after EOF")
        row["peers"][0]["returning"] = row["latest"] + LATE
        self.assertEqual(validate(row), "inconclusive")

    def test_delayed_report_does_not_identify_a_late_timer(self):
        row = rows("trials.jsonl")[2]
        reader = row["host"]["readers"][0]
        reader["observed"] = reader["fired"]
        reader["callback"] = reader["fired"]
        self.assertEqual(validate(row), "late report start")
        reader["callback"] = reader["observed"] + MS
        self.assertEqual(validate(row), "inconclusive")
        reader["callback"] = 0
        with self.assertRaisesRegex(ValueError, "timestamps"):
            validate(row)

    def test_missing_or_mismatched_reader(self):
        row = rows("trials.jsonl")[2]
        self.assertEqual(crossing(None, {}, 0, 0), "inconclusive")
        readers = row["host"]["readers"]
        readers[0], readers[2] = readers[2], readers[0]
        with self.assertRaisesRegex(ValueError, "reader identity"):
            validate(row)

    def test_original_window_and_failure_cannot_move(self):
        row = rows("trials.jsonl")[1]
        row["verdict"]["error"] = "old body deadline exceeded its observation window by 650.0 ms"
        with self.assertRaisesRegex(ValueError, "observation bracket"):
            validate(row)
        row = rows("trials.jsonl")[2]
        row["host"]["readers"][0]["due"] += MS
        with self.assertRaisesRegex(ValueError, "body budget"):
            validate(row)

    def test_grace_and_body_sample_bounds(self):
        # A sample just past the cutoff can still display 300.0.
        sample(0, 300.0, LATE + 1, LATE + MS)
        with self.assertRaisesRegex(ValueError, "bracket"):
            sample(0, 299.0, LATE + 1, LATE + MS)
        for name in ("old_failure_ms", "stop_ms"):
            row = rows("trials.jsonl")[3]
            row["verdict"][name] = 0
            with self.assertRaisesRegex(ValueError, "bracket"):
                validate(row)

    def test_sends_and_timer_need_causal_order(self):
        row = rows("trials.jsonl")[3]
        first = row["peers"][0]
        first["sends"][1][0] = row["reports"][1][1] + MS
        with self.assertRaisesRegex(ValueError, "timestamps"):
            validate(row)
        row = rows("trials.jsonl")[2]
        reader = row["host"]["readers"][0]
        reader["fired"] = reader["start"] - MS
        with self.assertRaisesRegex(ValueError, "timestamps"):
            validate(row)
