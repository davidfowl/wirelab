"""Offline CI contract checks. No sockets, builds or timed workloads."""
import csv
from itertools import count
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
        # The historical CSV predates the nightly resource and progress columns.
        extra = dict(active_ns=30_000_000_000, server_cpu_ns=10_000_000_000, client_cpu_ns=5_000_000_000,
                     before_settle_kib=60000, steady_count=20, steady_min=10, steady_max=20)
        with (Path(__file__).parent / "results.csv").open() as stream:
            return [{k: v if k == "server" else float(v) for k, v in row.items()} | extra
                    for row in csv.DictReader(stream) if row["server"] == name]

    def test_independent_verdicts(self):
        for name, missed in (("C#", []), ("Blood", ["simulated miss"])):
            rows = self.samples(name)

            def replay(server, periods, seconds, record, *, resources):
                self.assertEqual((server, periods, seconds), (name, 20, 30))
                self.assertIs(resources, True)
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
        for name, counts, progress, verdict in (("all", healthy, (20, 10, 10), 0),
                                                ("missing", short, (19, 10, 20), 1),
                                                ("zero", short + [0], (20, 0, 20), 1)):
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
                  patch.object(run, "process_clock") as clock,
                  patch.object(run.time, "monotonic_ns", side_effect=count(step=20)),
                  patch.object(run.time, "process_time_ns", side_effect=count(step=3)),
                  patch.object(run.Traffic, "run", traffic)):
                clock.return_value.side_effect = count(step=7)
                child = start.return_value
                child.communicate.return_value = ("stopped\n", None)
                child.returncode = 0
                path = self.path.with_name(name + ".csv")
                result = nightly.run("C#", path)
                clock.assert_called_once_with(child.pid)
                with path.open() as stream:
                    reader = csv.DictReader(stream)
                    self.assertEqual(reader.fieldnames, fields)
                    rows = list(reader)
                self.assertEqual([int(row["period"]) for row in rows], list(range(20)))
                self.assertEqual({(row["served"], row["refused"]) for row in rows}, {("208", "8")})
                for period, row in enumerate(rows):
                    self.assertEqual((int(row["steady_count"]), int(row["steady_min"]), int(row["steady_max"])),
                                     progress if period == 9 else (20, 10, 10))
                    self.assertEqual((int(row["active_ns"]), int(row["server_cpu_ns"]),
                                      int(row["client_cpu_ns"]), int(row["before_settle_kib"])),
                                     (20, 7, 3, 3000))
                self.assertEqual(result, verdict)

    def test_only_rss_gets_the_longer_warmup(self):
        def traffic(instance, seconds):
            instance.completed = [1] * run.STEADY
            instance.small.append(.001)

        # The step after the third sample must still fail, even if the
        # process stays at that level throughout the RSS comparison.
        samples = [dict(free=run.BUDGET, threads=2, sockets=1) for _ in range(16)]
        for row in samples[3:]:
            row.update(threads=7, sockets=2)
        # Earlier high RSS would hide growth if the short baseline were used.
        rss = iter([1000] + [3000] * 10 + [1000] * 3 + [1100, 1100, 1101])

        def memory(pid, file, key):
            return next(rss) if key == "VmRSS" else 3000

        with (patch.object(run, "socket"), patch.object(run, "asyncio"),
              patch.object(run.subprocess, "Popen") as start, patch.object(run, "ask", lambda *_: b""),
              patch.object(run, "memory", memory), patch.object(run, "quiet", side_effect=samples),
              patch.object(run.Traffic, "run", traffic)):
            child = start.return_value
            child.communicate.return_value = ("stopped\n", None)
            child.returncode = 0
            _, missed = run.soak("C#", 16, 6, lambda row: None, warm=2, rss_warm=10)
        self.assertIn("period 3: 2 sockets, first quiet count was 1", missed)
        self.assertIn("period 5: 7 threads, first quiet count was 2", missed)
        self.assertIn("quiet RSS grew from 1000 to 1101 KiB", missed)

    def test_rss_warmup_cannot_disable_growth_check(self):
        for skip in (1, 15, 16):
            with self.assertRaises(ValueError):
                run.soak("C#", 16, 6, warm=2, rss_warm=skip)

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
        def interrupt(server, periods, seconds, record, *, resources):
            record(self.samples(server)[0])
            raise TimeoutError

        with patch.object(nightly, "soak", interrupt), self.assertRaises(TimeoutError):
            nightly.run("Blood", self.path)
        self.assertEqual(len(self.path.read_text().splitlines()), 2)

    def test_incomplete_success_is_an_error(self):
        with patch.object(nightly, "soak", return_value=([], [])), self.assertRaises(ValueError):
            nightly.run("C#", self.path)

    def test_bad_sample(self):
        def invalid(server, periods, seconds, record, *, resources):
            record(dict(self.samples(server)[0], served="invalid"))

        with patch.object(nightly, "soak", invalid), self.assertRaises(ValueError):
            nightly.run("Blood", self.path)
        self.assertNotIn("invalid", self.path.read_text())

    def test_wrong_lane_or_period(self):
        for index, change in enumerate((dict(server="C#"), dict(period=2), dict(p99_ms=float("nan")),
                                        dict(server_cpu_ns=float("inf")), dict(steady_count="20"))):
            def invalid(server, periods, seconds, record, *, resources):
                record(dict(self.samples(server)[0], **change))

            with self.subTest(change=change), patch.object(nightly, "soak", invalid):
                with self.assertRaises(ValueError):
                    nightly.run("Blood", self.path.with_name(f"{index}.csv"))

    def test_duplicate(self):
        def duplicate(server, periods, seconds, record, *, resources):
            first = self.samples(server)[0]
            record(first)
            record(first)

        with patch.object(nightly, "soak", duplicate), self.assertRaises(ValueError):
            nightly.run("Blood", self.path)
        self.assertEqual(len(self.path.read_text().splitlines()), 2)
