"""Offline CI contract checks. No sockets, builds or timed workloads."""
import csv
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from . import nightly, run


class Nightly(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "periods.csv"

    def samples(self, name):
        with (Path(__file__).parent / "results.csv").open() as stream:
            return [{k: v if k == "server" else float(v) for k, v in row.items()}
                    for row in csv.DictReader(stream) if row["server"] == name]

    def test_independent_verdicts(self):
        for name, missed in (("C#", []), ("Blood", ["simulated miss"])):
            rows = self.samples(name)

            def replay(server, periods, seconds, record):
                self.assertEqual((server, periods, seconds), (name, 20, 30))
                for row in rows:
                    record(row)
                return rows, missed

            with patch.object(nightly, "soak", replay):
                path = self.path.with_name(name + ".csv")
                self.assertEqual(nightly.run(name, path), int(bool(missed)))
                self.assertEqual(len(path.read_text().splitlines()), 21)
                self.assertNotIn("simulated miss", path.read_text())

    def test_steady_progress_each_period(self):
        fields = list(self.samples("C#")[0])
        settled = dict(free=run.BUDGET, threads=2, sockets=1)
        # Keep all aggregate samples identical. In period 9 one client
        # compensates for a missing result or a peer with no successes.
        healthy = [10] * 20
        short = [20] + [10] * 18
        for name, counts, verdict in (("all", healthy, 0), ("missing", short, 1), ("zero", short + [0], 1)):
            periods = iter(range(20))

            def traffic(instance, seconds):
                instance.completed = counts if next(periods) == 9 else healthy
                instance.small.append(.001)
                instance.served = sum(instance.completed) + 8  # successful burst uploads
                instance.refused = 8

            # Synchronous stand-ins avoid even the event loop's socket pair.
            with (self.subTest(name=name), patch.object(run, "socket"), patch.object(run, "asyncio"),
                  patch.object(run.subprocess, "Popen") as start, patch.object(run, "ask", lambda *_: b""),
                  patch.object(run, "memory", return_value=3000), patch.object(run, "quiet", return_value=settled),
                  patch.object(run.Traffic, "run", traffic)):
                child = start.return_value
                child.communicate.return_value = ("stopped\n", None)
                child.returncode = 0
                path = self.path.with_name(name + ".csv")
                result = nightly.run("C#", path)
                with path.open() as stream:
                    reader = csv.DictReader(stream)
                    self.assertEqual(reader.fieldnames, fields)
                    rows = list(reader)
                self.assertEqual([int(row["period"]) for row in rows], list(range(20)))
                self.assertEqual({(row["served"], row["refused"]) for row in rows}, {("208", "8")})
                self.assertEqual(result, verdict)

    def test_threads_that_stay(self):
        def verdicts(name, counts):
            rows = [{"threads": count} for count in counts]
            return [run.staying(name, rows[:end], counts[0]) for end in range(1, len(rows) + 1)]

        # One burst of the .NET pool, as in the four hours at 4884ec8d.
        self.assertEqual(set(verdicts("C#", [27, 35, 30, 25, 33, 32, 26])), {None})
        # A thread or two lost in every period, and a step that never comes down.
        self.assertEqual(verdicts("C#", [27, 29, 31, 33, 35, 37])[-2:], [None, 33])
        self.assertEqual(verdicts("C#", [27, 40, 40, 40])[-1], 40)
        # Our workers are a fixed number.
        self.assertEqual(verdicts("Blood", [12, 13]), [None, 13])

    def test_partial_capture_fails_and_preserves_first_period(self):
        def interrupt(server, periods, seconds, record):
            record(self.samples(server)[0])
            raise TimeoutError

        with patch.object(nightly, "soak", interrupt), self.assertRaises(TimeoutError):
            nightly.run("Blood", self.path)
        self.assertEqual(len(self.path.read_text().splitlines()), 2)

    def test_incomplete_success_is_an_error(self):
        with patch.object(nightly, "soak", return_value=([], [])), self.assertRaises(ValueError):
            nightly.run("C#", self.path)

    def test_bad_sample(self):
        def invalid(server, periods, seconds, record):
            record(dict(self.samples(server)[0], served="invalid"))

        with patch.object(nightly, "soak", invalid), self.assertRaises(ValueError):
            nightly.run("Blood", self.path)
        self.assertNotIn("invalid", self.path.read_text())

    def test_wrong_lane_or_period(self):
        for index, change in enumerate((dict(server="C#"), dict(period=2), dict(p99_ms=float("nan")))):
            def invalid(server, periods, seconds, record):
                record(dict(self.samples(server)[0], **change))

            with self.subTest(change=change), patch.object(nightly, "soak", invalid):
                with self.assertRaises(ValueError):
                    nightly.run("Blood", self.path.with_name(f"{index}.csv"))

    def test_duplicate(self):
        def duplicate(server, periods, seconds, record):
            first = self.samples(server)[0]
            record(first)
            record(first)

        with patch.object(nightly, "soak", duplicate), self.assertRaises(ValueError):
            nightly.run("Blood", self.path)
        self.assertEqual(len(self.path.read_text().splitlines()), 2)
