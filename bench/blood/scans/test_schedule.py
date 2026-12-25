"""Check balance and observer rejection independently of the native timing runs."""
from collections import Counter
import csv
from pathlib import Path
import unittest

from bench.blood.scans.report import host_rates, host_schedule
from bench.blood.scans.run import schedule, workloads


class ScanOrder(unittest.TestCase):
    def test_each_rotation_sees_both_orders(self):
        launches = list(schedule(12, True))
        self.assertEqual(len(launches), 24)
        counts = Counter()
        for i in range(0, len(launches), 4):
            group = launches[i:i + 4]
            self.assertEqual([name for _, _, name, _ in group],
                             ["baseline", "candidate", "candidate", "baseline"])
            for _, position, name, order in group:
                self.assertEqual(order, group[0][3])
                self.assertCountEqual(order, workloads().keys())
                for slot, case in enumerate(order):
                    counts[name, position, slot, case] += 1
        # Each of two builds sees each case in each slot once as first
        # host and once as second host. Mutating the rotation breaks this.
        self.assertEqual(len(counts), 2 * 2 * len(workloads()) ** 2)
        self.assertEqual(set(counts.values()), {1})

    def test_four_host_total_cancels_linear_drift(self):
        rows = []
        for launch, (pair, position, build, order) in enumerate(schedule(12, True)):
            for index, case in enumerate(order):
                count = index + 1
                rows.append(dict(pair=pair, position=position, build=build, case=case,
                                 requests=count, cpu_ns=(100 + launch) * count))
        self.assertEqual(host_schedule(rows, 12), "ABBA")
        base, changed = host_rates(rows, "cpu_ns", 1)
        self.assertNotEqual(base, changed)
        base, changed = host_rates(rows, "cpu_ns", 2)
        self.assertEqual(base, changed)
        self.assertEqual(base, [101.5, 105.5, 109.5, 113.5, 117.5, 121.5])

    def test_incomplete_cycle_rejected(self):
        with self.assertRaises(ValueError):
            list(schedule(10, True))

    def test_original_rows_and_label_swap(self):
        with Path(__file__).with_name("results").joinpath("paired.csv").open() as source:
            rows = list(csv.DictReader(source))
        self.assertEqual(host_schedule(rows, 12), "alternating")
        rows[0]["case"], rows[1]["case"] = rows[1]["case"], rows[0]["case"]
        with self.assertRaises(ValueError):
            host_schedule(rows, 12)


if __name__ == "__main__":
    unittest.main()
