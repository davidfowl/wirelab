import json
from pathlib import Path
import unittest

from .control import check
from .summary import validate
from .report import classify, intervals, summary, THRESHOLD


class Evidence(unittest.TestCase):
    def test_endpoint(self):
        row = dict(lo=10, hi=11, verified=80, next=THRESHOLD + 10)
        self.assertEqual(classify(row), "ambiguous")
        row["next"] += 1
        self.assertEqual(classify(row), "before_verification")
        row["next"] = THRESHOLD + 80
        self.assertEqual(classify(row), "pause")
        row["next"] = THRESHOLD + 9
        self.assertEqual(classify(row), "short")

    def test_packet_join(self):
        trace = dict(start_ns=0, end_ns=40, before=[1, 101, 1], after=[39, 139, 39],
                     waiter=dict(port=2, connected=5, sent=8, received=12),
                     clients=[dict(port=1, sends=[3, 15, 30], replies=[10, 25])],
                     packets={"1": [105, 120], "2": [107]})
        missed = [dict(index=0, number=2)]
        result = summary(list(intervals(trace)), missed)
        self.assertEqual(result["gaps"]["short"], 2)
        self.assertEqual(missed[0]["previous"]["lo"], 20)
        for stamps in ([105], [105, 120, 131], [120, 105], [105, 105], [105, None]):
            trace["packets"]["1"] = stamps
            with self.assertRaises(ValueError):
                list(intervals(trace))

    def test_prefix_cannot_replace_final_stamp(self):
        row = json.loads(Path(__file__).with_name("controls.json").read_text())[-1]
        row["packet"] = row["prefix"][0]
        with self.assertRaisesRegex(ValueError, "late receive"):
            check(row, "split")

    def test_changed_summary(self):
        for change in ("counts", "failure", "peer", "clock"):
            rows = Path(__file__).with_name("first.jsonl").read_text().splitlines()
            row = next(r for r in map(json.loads, rows) if r["name"] == "3-ordinary-stamp")
            if change == "counts":
                row["gaps"]["short"] += row["gaps"]["pause"]
                row["gaps"]["pause"] = 0
            elif change == "failure":
                row["misses"][0]["failed"] = 0
            elif change == "peer":
                row["misses"][0]["index"] = row["misses"][1]["index"]
            else:
                row["after"][0] = row["worst"]["start"] - 1
            with self.subTest(change=change), self.assertRaises(ValueError):
                validate(row, row["name"])
