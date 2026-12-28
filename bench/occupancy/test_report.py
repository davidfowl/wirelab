import csv
from pathlib import Path
import unittest

from bench.occupancy.report import validate


class ReportTests(unittest.TestCase):
    def setUp(self):
        self.rows = self.read("results.csv")

    def read(self, name):
        with Path(__file__).with_name(name).open(newline="") as stream:
            return list(csv.DictReader(stream))

    def test_record(self):
        for rows in (self.rows, self.read("separate.csv")):
            groups = validate(rows)
            self.assertEqual(set(groups), {"C#", "Blood", "Rattle", "Kestrel"})
            self.assertEqual(sum(r["requests"] for group in groups.values() for r in group), 65536)

    def test_missing_measurement(self):
        with self.assertRaises(ValueError):
            validate(self.rows[:-1])
        with self.assertRaises(ValueError):
            validate(self.rows[:2])

    def test_reject_altered_arm(self):
        for key, value in [("queue_min", 0), ("trial", 2), ("held", 0), ("requests", 128),
                           ("rate", 5), ("cpu_ns", 0), ("final_sockets", 999),
                           ("refill_sockets", 3), ("held_sockets", 0), ("refill_ns", 0),
                           ("due_64_ns", 0), ("due_4_ns", 0)]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                validate([self.rows[0], {**self.rows[1], key: value}, *self.rows[2:]])

    def test_retention(self):
        for name in ("retention.csv", "repeat.csv"):
            rows = self.read(name)
            groups = validate(rows, retention=True)
            self.assertEqual(set(groups), {"C#", "Blood", "Rattle", "Kestrel"})
            self.assertEqual(sum(row["requests"] for group in groups.values() for row in group), 65536)
        with self.assertRaisesRegex(ValueError, "missing native"):
            validate([r for r in rows if r["server"] != "Blood"], retention=True)

    def test_retention_controls(self):
        rows = self.read("retention.csv")
        held = rows[1]
        events = held["events"]
        for key, value in [
            ("events", events.replace("recovered(0,0)", "recovered(0,1)")),
            ("events", events.replace("second(8)", "")),
            ("events", events.replace("held(6,6)", "held(6,5)")),
            ("events", events.replace("first(1)", "first(2)")),
            ("quiet_ns", int(held["refilled_ns"]) + 499_999_999),
            ("blocked_ns", held["before_ns"]),
            ("refilled_ns", held["blocked_ns"]),
            ("blocked_anon_kib", int(held["blocked_pss_kib"]) + 1),
            ("quiet_pss_kib", 0),
            ("open_tx_bytes", 0),
            ("blocked_tx_bytes", 0),
        ]:
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                validate([rows[0], {**held, key: value}, *rows[2:]], retention=True)
        with self.assertRaisesRegex(ValueError, "send queues"):
            validate([{**rows[0], "blocked_tx_bytes": 1}, *rows[1:]], retention=True)

    def test_equal_socket_count_cannot_hide_a_survivor(self):
        from unittest.mock import patch
        from bench.occupancy import retention

        with (patch.object(retention, "sockets", return_value=2),
              patch.object(retention, "owned", return_value={123, 456}),
              patch.object(retention.Retention, "sample"),
              patch.object(retention, "sleep")):
            recorder = retention.Retention(1, baseline=2)
            recorder.first = {("server", "client"): (456, 1024)}
            with self.assertRaisesRegex(RuntimeError, "incomplete socket recovery"):
                recorder.recovered()
            self.assertEqual(recorder.events[-1], "recovered(0,1)")
