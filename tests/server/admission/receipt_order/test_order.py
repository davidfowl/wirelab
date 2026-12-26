import json
import unittest

from . import delayed, report
from .saved import ROOT


class Order(unittest.TestCase):
    def test_strict(self):
        # Receipt in [10, 20], verification at 30, next attempt at 40.
        for bounds, expected in (((1, 9), "before receipt"), ((21, 29), "before verification"),
                                 ((31, 39), "after verification"), ((41, 50), "after attempt")):
            self.assertEqual(report.classify(10, 20, 30, 40, *bounds), expected)
        for bounds in ((9, 10), (11, 12), (20, 25), (22, 30), (30, 35), (39, 40), (40, 41), (5, 45)):
            self.assertEqual(report.classify(10, 20, 30, 40, *bounds), "unresolved")

    def test_lean_requires_claim(self):
        with self.assertRaisesRegex(ValueError, "decide"):
            report.prove([("after verification", (10, 20, 30, 40, 30, 35))])

    def test_cannot_swap_controls(self):
        for held in (False, True):
            folder = ROOT / ("held" if held else "verified")
            report.control(folder, held)
            with self.assertRaises(ValueError):
                report.control(folder, not held)

    def test_join(self):
        def change_event(row):
            event = next(e for e in row["selected"]["events"] if e["name"] == "retire")
            event["extra"] += 1

        def early(row):
            worker = row["misses"][0]["worker"]
            worker["scan"] = worker["stamp"] + 99

        for change in (change_event, early,
                       lambda r: r["misses"][0].update(order="before verification"),
                       lambda r: r["misses"][0]["worker"].update(port=1),
                       lambda r: r["misses"][0]["worker"].update(number=1),
                       lambda r: r["misses"][0]["worker"].update(follow=r["gate"]["end"]),
                       lambda r: r["gate"].update(ready=False),
                       lambda r: r.update(poll_to_accept_ms=0),
                       lambda r: r["selected"].update(packets=[1, 2])):
            row = json.loads((ROOT / "delayed.json").read_text())
            delayed.validate(row)
            change(row)
            with self.subTest(change=change.__code__.co_firstlineno), self.assertRaises(ValueError):
                delayed.validate(row)
