"""Replay both ways for a timely listener result to precede a late stop."""
import json
from unittest import TestCase
from unittest.mock import patch

from .replay import HERE, bounds, replay, timeout


class StopReport(TestCase):
    def setUp(self):
        self.rows = [json.loads(line) for line in (HERE / "controls.jsonl").read_text().splitlines()]
        self.host, self.reader = self.rows[1:]

    def test_distinct_delays(self):
        _, host, reader = replay(self.rows, controls=True)
        self.assertLess(host[-1], reader[-2])

    def test_keep_timeout(self):
        start = round(self.host["portable"]["2"]["origin"] * 1e9)
        for row, update in ((self.host["verdict"], {"restart": True}),
                            (self.host["verdict"], {"type": "other"}),
                            (self.host["portable"]["1"], {"origin": 0.0}),
                            (self.host["reads"]["3"], {"bytes": 0})):
            with self.subTest(update=update), patch.dict(row, update), self.assertRaises(ValueError):
                timeout(self.host, start)

    def test_changed_observation(self):
        report = self.host["stop_report"]
        for update in ({"pending": 1}, {"received": report["checked"]},
                       {"returned": report["received"] - 1}, {"host": ""},
                       {"before": [report["before"][0], 0, 0]}):
            with self.subTest(update=update), patch.dict(report, update), self.assertRaises(ValueError):
                bounds(self.host)

    def test_cannot_swap_causes(self):
        for row, mode in ((self.host, "reader"), (self.reader, "host")):
            with patch.dict(row, stop_delay=mode), self.assertRaises(ValueError):
                bounds(row)

    def test_print_can_finish_after_receipt(self):
        report = self.reader["stop_report"]
        report["host"] = report["host"].split(" printed=")[0] + f' printed={report["received"] + 1}'
        _, (lo, _), _ = bounds(self.reader)
        self.assertEqual(lo, report["returned"] - report["received"])

    def test_bounds_cannot_attribute_every_nanosecond(self):
        report = self.reader["stop_report"]
        _, original, _ = bounds(self.reader)
        report["received"] += 1
        self.assertEqual(bounds(self.reader)[1], original)

    def test_shared_control_cpu(self):
        for row in self.rows:
            row["masks"]["server"] = row["masks"]["client"]
        with self.assertRaisesRegex(ValueError, "control CPUs"):
            replay(self.rows, controls=True)

    def test_lost_join(self):
        report = self.host["stop_report"]
        _, tail = report["host"].split(" joined=")
        report["host"] = f'stop listener={self.host["clock"]["armed"]} joined={tail}'
        with self.assertRaises(ValueError):
            bounds(self.host)

    def test_cannot_charge_whole_episode_twice(self):
        first = self.host["client"]["2"][0]
        last = self.host["stop_report"]["after"]
        last[1] = first[1] + self.host["end"] - self.host["begin"] - (last[2] - first[2]) + 1
        with self.assertRaisesRegex(ValueError, "client charge"):
            bounds(self.host)
