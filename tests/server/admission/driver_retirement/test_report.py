"""Check saved evidence independently of the network and compiler."""
import json
from pathlib import Path
import unittest

from . import report

HERE = Path(__file__).resolve().parent


class Paired(unittest.TestCase):
    def setUp(self):
        self.data = json.loads((HERE / "first.json").read_text())
        self.rows = self.data["launches"]

    def test_block_balance(self):
        cells = {(split, name) for split in (True, False) for name in ("threads", "loop")}
        launches = [(r["split"], r["name"].split("-")[-1]) for r in self.rows]
        for i in range(4):
            self.assertEqual(set(launches[4*i:4*i+4]), cells)
            self.assertEqual(set(launches[i::4]), cells)

    def test_partial_observation(self):
        for name in ("first", "repeat"):
            data = json.loads((HERE / (name + ".json")).read_text())
            report.validate(data)
            self.assertEqual(sum(bool(report.incomplete(r)) for r in data["launches"]), 2)

    def test_wrong_schedule(self):
        for rows in (self.rows[:-1], self.rows + self.rows[:1], self.rows[::-1]):
            with self.assertRaises(ValueError):
                report.validate(dict(self.data, launches=rows))

    def test_mismatched_fields(self):
        r = self.rows[0]
        for key, bad in (("driver", self.rows[1]["driver"]), ("split", True),
                         ("server_cpus", r["client_cpus"]), ("unattempted", 1),
                         ("replies", 5247), ("poll_to_accept_ms", 0),
                         ("waiter_ms", 0), ("retirements", 0), ("waiter_offset_ns", 1)):
            with self.subTest(key=key), self.assertRaises(ValueError):
                report.validate(dict(self.data, launches=[{**r, key: bad}, *self.rows[1:]]))

    def test_unmatched_decision_stays_open(self):
        r = dict(self.rows[0], survivors=[])
        self.assertTrue(report.incomplete(r))

    def test_recheck(self):
        worker, = self.rows[0]["survivors"]
        for key, bad in (("observed", -1), ("scan", worker["stamp"] + 99),
                         ("recheck", False), ("recheck_read", worker["read"] + 1),
                         ("verified", worker["respond"] - 1), ("number", 41)):
            with self.subTest(key=key), self.assertRaises(ValueError):
                report.survivors.check({**worker, key: bad})

    def test_repeated_decision(self):
        r = self.rows[0]
        r["retirements"] += 1
        r["survivors"] *= 2
        with self.assertRaises(ValueError):
            report.validate(self.data)

    def test_drained_runs(self):
        for name, losses, skipped, continued in (("drained", 1, 25, 0), ("confirm", 3, 59, 1)):
            data = json.loads((HERE / (name + ".json")).read_text())
            self.assertEqual(data["settings"]["drain_ms"], 1000)
            workers = report.validate(data)
            self.assertEqual(len(workers), losses + continued)
            rows = data["launches"]
            self.assertTrue(all("pressure" in r and "inconclusive" not in r for r in rows))
            self.assertEqual(sum(r["unattempted"] for r in rows), skipped)
            self.assertEqual(sum(r["failed"] for r in rows), losses)
            for r in rows:
                for m in r["misses"]:
                    self.assertTrue(report.incomplete(r))
                    self.assertEqual(report.order.classify(m["worker"]), "between")

    def test_counter_bounds(self):
        row = self.rows[0]
        row["server"]["cpu_ns"] = row["server"]["workers_end_ns"]
        with self.assertRaises(ValueError):
            report.validate(self.data)

    def test_percentiles(self):
        self.rows[0]["pause_ms"]["99"] = float("nan")
        with self.assertRaises(ValueError):
            report.validate(self.data)
