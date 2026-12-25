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

    def assert_invalid(self, name, *changes):
        rows = Path(__file__).with_name("first.jsonl").read_text().splitlines()
        for change in changes:
            row = next(r for r in map(json.loads, rows) if r["name"] == name)
            validate(row, name)
            change(row)
            with self.subTest(line=change.__code__.co_firstlineno), self.assertRaises(ValueError):
                validate(row, name)

    def test_selected_interval(self):
        self.assert_invalid("1-ordinary-stamp",
            lambda r: r["worst"].update(index=128),
            lambda r: r["worst"].update(number=40),
            lambda r: r["worst"].update(port=65536),
            lambda r: r["worst"].update(next=r["worst"]["verified"]),
            lambda r: r.update(max_width_ns=0),
            lambda r: r.update(max_width_ns=r["max_width_ns"] + 1),
            lambda r: r.update(pauses_at_least_100ms=r["gaps"]["pause"] + 1),
            lambda r: r["to_verified_ms"].update({"100": 0}))

    def test_conflicting_observations(self):
        self.assert_invalid("3-ordinary-stamp",
            lambda r: r.update(waiter_ms=5000),
            lambda r: r.update(worst=r["misses"][0]["previous"]),
            lambda r: r["worst"].update(index=r["misses"][0]["index"]),
            lambda r: r["worst"].update(port=r["misses"][0]["previous"]["port"]),
            lambda r: r["misses"][0]["previous"].update(port=r["misses"][1]["previous"]["port"]))

    def test_plain_failure(self):
        def impossible_round(row):
            row["misses"][0]["number"] += 30
            row["replies"] += 30
            row["unattempted"] -= 30

        self.assert_invalid("2-ordinary-plain",
            impossible_round,
            lambda r: r.update(waiter_ms=-1),
            lambda r: r["misses"][0].update(index=128),
            lambda r: r["misses"][0].update(failed=0),
            lambda r: r["misses"][0].update(pause_ns=-1),
            lambda r: r["misses"][0].update(sleep=[r["misses"][0]["sleep"][0]] * 2),
            lambda r: r["misses"].reverse())
