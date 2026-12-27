from copy import deepcopy
import csv
import json
from fractions import Fraction
import unittest

from .report import gates, HERE, loops, replay


class Matched(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with (HERE / "trials.jsonl").open() as file:
            cls.rows = list(map(json.loads, file))

    def test_complete(self):
        self.assertEqual(len(replay(self.rows)), 72)
        self.assertEqual(sum(row["all"][0] for row in self.rows), 294912)

    def test_launch_identity(self):
        for field in ("Http11.dll", "Paired.dll", "Paired.runtimeconfig.json", "Paired.deps.json"):
            rows = deepcopy(self.rows)
            rows[3]["pins"][field] = "0" * 64
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "library|host"):
                replay(rows)
        rows = deepcopy(self.rows)
        for row in rows:
            if row["engine"] == "Kestrel":
                row["core"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "engine"):
            replay(rows)
        collapsed = deepcopy(self.rows)
        for row in collapsed:
            row["pins"]["Http11.dll"] = collapsed[0]["pins"]["Http11.dll"]
        with self.assertRaisesRegex(ValueError, "identical libraries"):
            replay(collapsed)

    def test_missing_and_mixed(self):
        with self.assertRaises(ValueError):
            replay(self.rows[:-1])
        with self.assertRaisesRegex(ValueError, "rotation"):
            replay(self.rows[::-1])
        for field in ("fresh", "reused", "all", "clients"):
            rows = deepcopy(self.rows)
            if field == "clients":
                rows[0][field][1][0] = rows[0]["wall_ns"] + 1
            else:
                rows[0][field][0] -= 1
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "client|latency"):
                replay(rows)
        rows = deepcopy(self.rows)
        rows[0]["all"][3] += 1
        with self.assertRaisesRegex(ValueError, "combined ranks"):
            replay(rows)

    def test_limits(self):
        # No independent timestamp or authoritative manifest in the archived summaries.
        rows = deepcopy(self.rows)
        for row in rows:
            row["pins"]["Paired.dll"] = "0" * 64
        rows[0]["cpu_ns"] *= 2
        self.assertEqual(len(replay(rows)), 72)

    def test_separation(self):
        self.assertTrue(gates([89, 90], [100, 102]))
        self.assertFalse(gates([89, Fraction(901, 10)], [100, 102]))
        self.assertFalse(gates([88, 89], [100, 111]))
        self.assertTrue(gates([88, 89], [100, 110]))

    def test_supplied_clock(self):
        with (HERE / "cost.csv").open() as file:
            rows = list(csv.reader(file))
        self.assertEqual(len(loops(rows)), 4)
        rows[1][-1] = "0"
        with self.assertRaisesRegex(ValueError, "helper loop"):
            loops(rows)
