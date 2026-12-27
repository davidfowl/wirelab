"""Adversarial edits to the measured stops. Keep negative portable results."""
import subprocess
import unittest

from .replay import HERE, check_prefixes, controls, early_callbacks, observations, pair, publication, recovery


class Publish(unittest.TestCase):
    def setUp(self):
        self.rows = pair.records(HERE / "controls.jsonl")

    def test_paired_replay(self):
        data = pair.records(HERE / "pair.jsonl")
        self.assertEqual(observations(HERE, data), (18, 108, 192))
        self.assertEqual(early_callbacks(data[:-2]), [(2, 995243866)])
        with self.assertRaisesRegex(ValueError, "unordered"):
            pair.episode(data)

    def test_isolated_repeat(self):
        rows = pair.records(HERE / "alone.jsonl")
        pins = pair.records(HERE / "pair.jsonl")[-1]["hosts"]
        pair.separate(rows, pins, isolated=(2,))
        publication(rows[0])
        self.assertEqual(check_prefixes(rows), 12)

    def test_every_other_placement(self):
        rows = pair.records(HERE / "pair.jsonl")[:-2]
        cpus = rows[0]["cpus"]
        previous, ticks = 0, dict.fromkeys(pair.JOBS, 0)
        for i, (row, (phase, cpu, traced)) in enumerate(zip(rows, pair.PLAN, strict=True), 1):
            with self.subTest(stop=i):
                args = row, cpus, cpu, traced, phase, previous, ticks
                if i == 2:
                    with self.assertRaisesRegex(ValueError, "unordered"):
                        pair.trial(*args)
                else:
                    self.assertEqual(pair.trial(*args), ("passed", []))
                previous = row["end"]

    def test_controls(self):
        controls(self.rows, self.rows[0]["binaries"], self.rows[0]["cpus"])

    def test_recovery_upper_bound(self):
        # The former check only bounded rounded times from below.
        row = self.rows[3]
        row["observation"]["reports"][-1][1] = 999999
        self.assertEqual(pair.traced(row), "check")
        with self.assertRaisesRegex(ValueError, "common stop origin"):
            recovery(row)

    def test_each_report_precedes_next_receipt(self):
        row = self.rows[4]
        reports = row["observation"]["reports"]
        reports[0][1] = reports[-1][1]
        with self.assertRaisesRegex(ValueError, "common stop origin"):
            recovery(row)

    def test_stop_byte_cannot_disappear(self):
        row = self.rows[3]
        self.assertEqual(row["reports"]["2"]["pending"], 42)
        row["reports"]["2"]["pending"] += 1
        self.assertEqual(pair.traced(row), "check")
        with self.assertRaisesRegex(ValueError, "earlier stop prefix"):
            publication(row)
        with self.assertRaises(subprocess.CalledProcessError) as error:
            check_prefixes([row])
        self.assertIn("stop bytes disappeared", error.exception.output)

    def test_stop_not_published(self):
        point = self.rows[1]["stop_report"]
        point["pending"] = 1
        with self.assertRaisesRegex(ValueError, "pipe count"):
            publication(self.rows[1], "host")

    def test_console_return_can_follow_client_read(self):
        row = self.rows[2]
        point = row["stop_report"]
        point["host"]["printed"] = point["received"] + 1
        publication(row, "reader")

    def test_incomplete_dump(self):
        row = self.rows[0]
        row["stop_report"]["host"]["printed"] = 0
        with self.assertRaisesRegex(ValueError, "unordered"):
            publication(row)

    def test_stop_samples_are_not_exchangeable(self):
        for index, delay in ((1, "reader"), (2, "host")):
            row = self.rows[index]
            row["stop_delay"] = delay
            with self.assertRaisesRegex(ValueError, "cross deadline"):
                publication(row, delay)

    def test_join_before_last_report(self):
        row = self.rows[0]
        row["stop_report"]["host"]["joined"] = max(w["printed"] for w in row["writers"]) - 1
        with self.assertRaisesRegex(ValueError, "unordered"):
            publication(row)

    def test_callback_before_dump(self):
        row = self.rows[0]
        row["third"]["end"] = row["stop_report"]["host"]["dumped"] + 1
        with self.assertRaisesRegex(ValueError, "unordered"):
            publication(row)

    def test_scheduler_accounting_can_cross_a_short_window(self):
        # As in the existing pipe replay, /proc deltas are checked over
        # the enclosing trial. They cannot partition this short interval.
        row = self.rows[0]
        point = row["stop_report"]
        point["after"][1] = point["before"][1] + 500_000_000
        self.assertLess(point["after"][0] - point["before"][0], 500_000_000)
        publication(row)

    def test_scheduling_counter_reversal(self):
        row = self.rows[0]
        row["stop_report"]["after"][2] = row["stop_report"]["before"][2] - 1
        with self.assertRaisesRegex(ValueError, "reversed stop counters"):
            publication(row)
