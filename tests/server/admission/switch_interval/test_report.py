"""Challenge the compact result replay without rebuilding a driver."""
import json
from pathlib import Path
import unittest

from . import report

HERE = Path(__file__).resolve().parent


class Replay(unittest.TestCase):
    def setUp(self):
        self.info = report.load(HERE / "first.json")
        self.rows = list(map(json.loads, (HERE / "first.jsonl").read_text().splitlines()))

    def reject(self, rows=None):
        with self.assertRaises(ValueError):
            report.validate(self.info, self.rows if rows is None else rows)

    def test_complete(self):
        for name in ("first", "repeat"):
            info = report.load(HERE / (name + ".json"))
            rows = list(map(json.loads, (HERE / (name + ".jsonl")).read_text().splitlines()))
            launches, _, _ = report.validate(info, rows)
            self.assertEqual(len(launches), 16)

    def test_interval(self):
        obs = self.rows[0]["switch"]
        for key in obs:
            with self.subTest(key=key):
                old, obs[key] = obs[key], 2500
                self.reject()
                obs[key] = old

    def test_incomplete(self):
        self.reject(self.rows[:-1])
        self.reject(self.rows + self.rows[:1])
        self.reject(self.rows[::-1])

    def test_shared_cpu(self):
        self.info["client"] = self.info["other"]
        self.reject()

    def test_swapped_cpu(self):
        self.info["client"], self.info["other"] = self.info["other"], self.info["client"]
        self.reject()

    def test_wrong_pattern(self):
        self.rows[0]["split"] = True
        self.reject()

    def test_relabel(self):
        # Swap two adjacent complete rows and rewrite both treatment labels.
        self.rows[0], self.rows[1] = self.rows[1], self.rows[0]
        for key in ("name", "switch"):
            self.rows[0][key], self.rows[1][key] = self.rows[1][key], self.rows[0][key]
        self.reject()

    def test_missing_retirement(self):
        miss = next(m for row in self.rows for m in row["misses"] if "worker" in m)
        del miss["worker"]
        self.reject()

    def test_missing_pause(self):
        row = next(r for r in self.rows if r["retained"])
        row["retained"].pop()
        self.reject()
