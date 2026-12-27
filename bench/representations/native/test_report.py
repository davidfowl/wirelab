"""Replay native and historical rustc rows and reject incomplete or inconsistent captures."""
from contextlib import redirect_stdout
import csv
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from .report import CAPTURES, paired, report, samples
from .run import workloads


def historical(name):
    study, mode = name.split("/")
    folder = Path(__file__).resolve().parents[1] / study
    engine = "rattle" if study == "lifetime" else "rust"
    if mode == "mixed":
        file = folder / "mixed.csv"
    else:
        file = (folder if mode == "serial" else folder / mode) / (engine + ".csv")
    with file.open() as data:
        rows = [r for r in csv.DictReader(data) if r["engine"] == engine]
    for row in rows:
        row["engine"] = "rust"  # Same compatibility label as the new runner.
    return rows


class ReportTest(unittest.TestCase):
    def test_native_schedules_agree_on_every_reply(self):
        root = Path(__file__).resolve().parent
        signatures = {}
        for run in ("two-cpus", "one-cpu"):
            seen = {}
            count = 0
            for name in CAPTURES:
                groups = samples(root / run / (name + ".csv"), name, "native", seen)
                count += sum(int(row["n"]) for pairs in groups.values()
                             for pair in pairs for row in pair.values())
            self.assertEqual(count, 2187264)
            if run == "two-cpus":
                signatures = seen
            else:
                self.assertEqual(seen, signatures)

    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def write(self, name, rows):
        path = self.root / (name + ".csv")
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", newline="") as file:
            writer = csv.DictWriter(file, fieldnames=rows[0].keys())
            writer.writeheader()
            writer.writerows(rows)
        return path

    def test_complete_compatibility_replay(self):
        self.assertEqual({p for p, _ in workloads(self.root, "rust", False)},
                         {self.root / (name + ".csv") for name in CAPTURES})
        for name in CAPTURES:
            self.write(name, historical(name))
        with redirect_stdout(StringIO()) as log:
            report(self.root, compat=True)
        self.assertEqual(len(log.getvalue().splitlines()), 36)
        self.assertIn("gap ", log.getvalue())
        with self.assertRaises(ValueError):
            report(self.root)  # Compatibility data cannot support a native result.

    def test_native_control(self):
        # Synthetic equal-cost comparisons should have zero wins and zero gaps.
        for name in CAPTURES:
            self.write(name, [dict(row, engine="native", cpu_ns=100, p50_us=1, p99_us=2,
                                   rss_kib=1024, private_dirty_kib=256) for row in historical(name)])
        with redirect_stdout(StringIO()) as log:
            report(self.root)
        self.assertTrue(log.getvalue().startswith("Native Rattle"))
        self.assertEqual(log.getvalue().count("0/6"), 35 * 4)
        self.assertEqual(log.getvalue().count("gap 0.0%"), 5 * 4)
        with self.assertRaises(ValueError):
            report(self.root, compat=True)

    def test_short_runs_are_opt_in(self):
        for name in CAPTURES:
            self.write(name, [dict(row, n=512) for row in historical(name)])
        with redirect_stdout(StringIO()):
            report(self.root, compat=True, smoke=True)
        with self.assertRaises(ValueError):
            report(self.root, compat=True)
        with self.assertRaises(ValueError):
            report(self.root, smoke=True)

    def test_bad_captures(self):
        for name in ("storage/serial", "lifetime/serial"):
            rows = historical(name)
            width = 3 if name == "lifetime/serial" else 2
            for error, group in [
                ("swapped cases", rows[width:2 * width] + rows[:width] + rows[2 * width:]),
                ("missing round", rows[3:]),
                ("missing case", [r for r in rows if r["case"] != rows[0]["case"]]),
                ("duplicate", [rows[0], *rows]),
                ("reordered", [rows[1], rows[0], *rows[2:]]),
                ("wrong signature", [dict(rows[0], signature="0" * 16), *rows[1:]]),
                ("no signature", [dict(row, signature="") for row in rows]),
                ("wrong engine", [dict(rows[0], engine="native"), *rows[1:]]),
                ("wrong count", [dict(rows[0], n=8192), *rows[1:]]),
                ("invalid latency", [dict(rows[0], p50_us="inf"), *rows[1:]]),
                ("invalid CPU", [dict(rows[0], cpu_ns="nan"), *rows[1:]]),
                ("missing memory", [dict(rows[0], rss_kib=0), *rows[1:]]),
            ]:
                with self.subTest(name=name, error=error), self.assertRaises(ValueError):
                    samples(self.write(name, group), name, "rust", {})

    def test_modes_share_signatures(self):
        signatures = {}
        name = "classification/serial"
        samples(self.write(name, historical(name)), name, "rust", signatures)
        name = "classification/split"
        altered = [dict(r, signature="1" * 16) for r in historical(name)]
        with self.assertRaisesRegex(ValueError, "signature"):
            samples(self.write(name, altered), name, "rust", signatures)

    def test_change_uses_each_baseline(self):
        data = [{"before": {"x": a}, "after": {"x": b}} for a, b in [(100, 80), (200, 240), (20, 10)]]
        base, trial, change, gap, wins = paired(data, "x")
        self.assertEqual((base, trial, gap, wins), (100, 80, None, 2))
        self.assertAlmostEqual(change, -20)
