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
