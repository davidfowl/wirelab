"""Check launch identity and matched comparisons independently of measured speed."""
import csv
from pathlib import Path
import unittest

from . import report
from .measure import order


def samples():
    yield ("round,size,position,mode,requests,new_connections,final_sweep,cpu_ns,wall_ns,"
           "p50_us,p99_us,allocated,gen0,gen2,pss_kib,rss_kib")
    for number, size, position, mode in order():
        yield f"{number},{size},{position},{mode},20000,0,1000,20000000,100000000,10,20,80000,1,0,1024,2048"


class Checks(unittest.TestCase):
    def test_recorded_runs(self):
        with Path(__file__).with_name("cost.csv").open(newline="") as source:
            sizes = report.read(source)
            source.seek(0)
            for row in csv.DictReader(source):
                group = sizes[int(row["size"])][row["mode"]]
                sample = group[int(row["round"]) - 1]
                self.assertEqual(sample["p99"], float(row["p99_us"]))
                self.assertEqual(sample["alloc"], int(row["allocated"]) / int(row["requests"]))

    def test_sizes_and_units(self):
        data = report.read(samples())
        self.assertEqual(list(data), [3, 1024])
        for group in data.values():
            self.assertEqual(list(group), ["default", "repeat", "success", "both"])
            for series in group.values():
                self.assertEqual(len(series), 8)
                self.assertEqual(series[0], dict(cpu=1, rps=200000, p50=10, p99=20, alloc=4, pss=1, rss=2))

    def test_launch_order(self):
        rows = list(samples())
        for bad in (rows[1:], rows[:-1], rows + rows[-1:], rows[:1] + rows[5:9] + rows[1:5] + rows[9:],
                    rows[:2] + rows[1:2] + rows[3:], rows[:-1] + [rows[-1] + ",0"], rows + [""]):
            with self.assertRaises(ValueError):
                report.read(bad)

    def test_bad_measurements(self):
        rows = list(samples())
        for field, value in (("requests", "19999"), ("new_connections", "1"), ("final_sweep", "999"),
                             ("cpu_ns", "0"), ("wall_ns", "0"), ("p50_us", "NaN"), ("p99_us", "inf"),
                             ("p50_us", "21"), ("allocated", "-1"), ("gen2", "2"), ("rss_kib", "")):
            with self.subTest(field=field), self.assertRaises(ValueError):
                row = rows[-1].split(",")
                row[report.HEADER.index(field)] = value
                report.read(rows[:-1] + [",".join(row)])

    def test_round_pairs_and_ties(self):
        data = {"success": [{"cpu": x} for x in (2, 4, 8, 16)],
                "both": [{"cpu": x} for x in (4, 3, 8, 8)]}
        self.assertEqual(report.compare(data, "cpu"), (-12.5, -50, 100, 2))
