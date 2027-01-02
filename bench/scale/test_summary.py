import csv
from pathlib import Path
import re
import tempfile
import unittest

from bench.scale.summary import load, report, verdict


def write(folder, name, rows):
    folder.mkdir(exist_ok=True)
    with (folder / name).open("w", newline="") as stream:
        out = csv.DictWriter(stream, ("case", "trial", "server", "rps", "cpu_us_per_request"))
        out.writeheader()
        out.writerows(rows)


def rounds(blood):
    return [dict(case="3 B", trial=trial, server=server, rps=rps, cpu_us_per_request=10)
            for trial, value in enumerate(blood, 1) for server, rps in (("nginx", 100), ("Blood", value))]


class Summary(unittest.TestCase):
    def test_one_lost_round_on_one_machine_is_not_a_lead(self):
        with tempfile.TemporaryDirectory() as work:
            a, b = Path(work, "a"), Path(work, "b")
            write(a, "warm-3b.csv", rounds([120, 130]))
            write(b, "warm-3b.csv", rounds([125, 99]))
            self.assertIn("1.20 to 1.30, ahead", report(load([a])))
            self.assertIn("0.99 to 1.30, 3 of 4", report(load([a, b])))

    def test_less_cpu_is_better(self):
        self.assertEqual(verdict([.8, .9], -1), "ahead")
        self.assertEqual(verdict([.8, .9], 1), "behind")
        self.assertEqual(verdict([1, 1], 1), "0 of 2")

    def test_reads_the_file_names_the_guest_writes(self):
        text = Path("scripts/azure/benchmark.sh").read_text()
        names = re.findall(r"^ +run ((?:warm|cold)\S*) ", text, re.M)
        self.assertEqual(names, ["warm-small", "warm-large", "warm-medium", "warm-large", "warm-small", "warm-large", "cold"])
        for name in names:
            with tempfile.TemporaryDirectory() as work:
                write(Path(work, "a"), f"{name}.csv", rounds([120]))
                self.assertIn("ahead", report(load([Path(work, "a")])))

    def test_a_missing_server_is_an_error(self):
        with tempfile.TemporaryDirectory() as work:
            write(Path(work, "a"), "warm-3b.csv", rounds([120, 130])[:-1])
            with self.assertRaises(ValueError):
                load([Path(work, "a")])

    def test_a_repeated_round_is_an_error(self):
        with tempfile.TemporaryDirectory() as work:
            for name in ("warm-1.csv", "warm-2.csv"):
                write(Path(work, "a"), name, rounds([120]))
            with self.assertRaises(ValueError):
                load([Path(work, "a")])


if __name__ == "__main__":
    unittest.main()
