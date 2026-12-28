import json
from unittest import TestCase
from unittest.mock import patch

from . import orders, report


class Replay(TestCase):
    def setUp(self):
        root = report.HERE
        self.pins = json.loads((root / "builds.json").read_text())
        self.active, self.idle = (list(map(json.loads, (root / name).read_text().splitlines()))
                                  for name in ("trials.jsonl", "idle.jsonl"))

    def check(self):
        return report.check(self.pins, self.active, self.idle)

    def test_original_and_reverse(self):
        rows, quiet = self.check()
        self.assertEqual(len(rows), 54)
        self.assertEqual(len(quiet), 18)
        names = [r["server"] for r in self.active if r["cohort"] == 1]
        order = [names[i:i+3] for i in range(0, len(names), 3)]
        self.assertEqual(order[:3], [["stock", "lazy", "repeat"], ["lazy", "repeat", "stock"],
                                    ["repeat", "stock", "lazy"]])
        self.assertEqual(order[3:], [o[::-1] for o in order[:3]])
        self.assertEqual(len(set(map(tuple, order))), 6)

    def test_pairing(self):
        rows, _ = self.check()
        for cohorts in report.SPLITS.values():
            for n, triple in enumerate(report.paired(rows, cohorts), 1):
                for index, name in enumerate(("stock", "lazy", "repeat")):
                    chosen = [r for r in self.active if r["server"] == name and
                              r["round"] == n and r["cohort"] in cohorts]
                    self.assertEqual(triple[index], sum(r["cpu_ns"] for r in chosen))
                    self.assertEqual(triple[index + 3], chosen[-1]["end_kib"])

    def test_missing_or_substituted_measurement(self):
        for field, value in (("client_cpu_ns", 0), ("client", "0" * 64),
                             ("library", self.pins["shipping"]["jit/Http11.dll"]),
                             ("checked", 95999), ("closed_kib", 0)):
            with self.subTest(field=field), patch.dict(self.active[0], {field: value}), self.assertRaises(ValueError):
                self.check()
        self.idle.pop()
        with self.assertRaises(ValueError):
            self.check()

    def test_duplicate_cohort(self):
        duplicate = dict(self.active[0], cohort=2)
        with patch.dict(self.active[1], duplicate), self.assertRaisesRegex(ValueError, "repeated"):
            self.check()

    def test_release_one_ns_early(self):
        row = self.active[0]
        row["released_ns"][1] = row["released_ns"][0] + row["wave_ns"][0] - 1
        with self.assertRaisesRegex(ValueError, "overlapping"):
            self.check()
        with self.assertRaises(ValueError):
            orders.verify([row])
