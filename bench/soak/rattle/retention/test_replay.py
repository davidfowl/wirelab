"""Keep the observed memory misses visible even if the harness changes."""
import csv
from pathlib import Path
from unittest import TestCase

from bench.soak import run
from bench.soak.rattle.retention import fixed

HERE = Path(__file__).parent


def samples(file):
    with (HERE / file).open() as stream:
        return list(csv.DictReader(stream))


class Retention(TestCase):
    def check_rounds(self, rows):
        first = rows[0]
        for period, row in enumerate(rows):
            self.assertEqual(row["server"], "Rattle")
            self.assertEqual(int(row["period"]), period)
            self.assertEqual(int(row["free"]), run.BUDGET)
            self.assertEqual((row["sockets"], row["threads"], row["errors"]), ("2", "67", "0"))
            self.assertGreater(int(row["steady_min"]), 0)
            self.assertLess(float(row["slowest_ms"]), run.SLOWEST * 1000)
            self.assertEqual(row["empty_kib"], first["empty_kib"])
            self.assertEqual(int(row["ceiling_kib"]), run.PLAN_KIB["Rattle"](int(row["empty_kib"])))
            self.assertGreaterEqual(int(row["peak_kib"]), int(row["quiet_kib"]))
            for field in ("active_ns", "server_cpu_ns", "client_cpu_ns"):
                self.assertGreater(int(row[field]), 0)
        self.assertGreater(int(rows[-1]["quiet_kib"]), int(first["quiet_kib"]) * run.GROWTH)

    def test_mixed(self):
        for file, high in (("../rehearsal.csv", True), ("second.csv", False)):
            rows = samples(file)
            self.assertEqual(len(rows), 2)
            self.check_rounds(rows)
            last = rows[-1]
            self.assertEqual(int(last["peak_kib"]) > int(last["ceiling_kib"]), high)

    def test_fixed(self):
        rows = samples("fixed.csv")
        self.assertEqual(len(rows), fixed.STARTS * fixed.ROUNDS)
        for start in range(fixed.STARTS):
            periods = [row for row in rows if int(row["start"]) == start]
            self.assertEqual(len(periods), fixed.ROUNDS)
            self.check_rounds(periods)
            for row in periods:
                self.assertEqual(int(row["served"]), 2 * run.STEADY + fixed.SLOTS)
                self.assertEqual(int(row["refused"]), fixed.SLOTS)
                self.assertEqual((row["steady_min"], row["steady_max"]), ("2", "2"))
                self.assertLessEqual(int(row["peak_kib"]), int(row["ceiling_kib"]))
