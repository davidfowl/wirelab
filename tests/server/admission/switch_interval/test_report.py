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
        for name in ("first", "repeat", "integration"):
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

    def test_percentiles(self):
        for field in ("pause_ms", "reply_ms"):
            values = self.rows[0][field]
            old = values["99"]
            for invalid in (values["100"] + 1, float("nan"), -1, True):
                values["99"] = invalid
                self.reject()
            values["99"] = old

    def test_outer_sample_overlap(self):
        self.rows[0]["server"]["workers_end_ns"] = self.rows[1]["server"]["workers_start_ns"] + 1
        self.reject()

    def test_concurrent_cpu_totals(self):
        row = self.rows[0]
        server = row["server"]
        duration = server["workers_end_ns"] - server["workers_start_ns"]
        row["client_cpu_ns"] = server["cpu_ns"] = duration
        report.validate(self.info, self.rows)
        for meter, key in ((row, "client_cpu_ns"), (server, "cpu_ns")):
            meter[key] = duration + 1
            self.reject()
            meter[key] = duration
