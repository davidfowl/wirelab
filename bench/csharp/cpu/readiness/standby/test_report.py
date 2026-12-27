import json
import lzma
from pathlib import Path
import unittest

from .report import read


class Standby(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with lzma.open(Path(__file__).with_name("final.jsonl.xz"), "rt") as stream:
            cls.lines = stream.readlines()

    def test_both_captures(self):
        for name in ("first", "final"):
            with lzma.open(Path(__file__).with_name(name + ".jsonl.xz"), "rt") as stream:
                rows = read(stream)
            self.assertEqual(len(rows), 16)
            for row in rows:
                expected = ([row["limit"]] * 5 if row["mode"] == "eager" else [0, 1, 2, 2, 2])
                self.assertEqual(expected, [s["sample"]["started"] for s in row["stages"]])

    def test_invalid_worker_counts(self):
        # First on-demand host follows the first eager host.
        for index, workers in ((0, 1), (1, 0), (2, 3), (4, 0)):
            row = json.loads(self.lines[1])
            row["stages"][index]["sample"]["started"] = workers
            with self.subTest(index=index), self.assertRaisesRegex(ValueError, "worker"):
                read([self.lines[0], json.dumps(row), *self.lines[2:]])

    def test_stage_order(self):
        row = json.loads(self.lines[0])
        row["stages"].reverse()
        with self.assertRaises(ValueError):
            read([json.dumps(row), *self.lines[1:]])

    def test_invalid_resource_counters(self):
        for field in ("allocated", "cpu_ns", "pss", "threads", "rss"):
            row = json.loads(self.lines[0])
            stage = row["stages"][2]
            target = stage if field in stage else stage["sample"]
            target[field] = 0
            with self.subTest(field=field), self.assertRaises(ValueError):
                read([json.dumps(row), *self.lines[1:]])

    def test_incomplete_series(self):
        for lines in (self.lines[:-1], self.lines[1:], self.lines[::-1]):
            with self.assertRaises(ValueError):
                read(lines)
