"""Check C pool sizing and both Linux process accounting paths."""
import csv
from pathlib import Path
import unittest
from unittest.mock import patch

from bench.scale import run


class Scale(unittest.TestCase):
    def test_slots(self):
        for connections, expected in [(4, 512), (1000, 1024)]:
            cmd = ["listener", "--scale", "18128"]
            self.assertEqual(run.command("C17", cmd, None, connections), [*cmd, str(expected)])

            for workers in (1, 4):
                self.assertEqual(run.command(f"C17 x{workers}", cmd, None, connections),
                                 [*cmd, str(expected), str(workers)])

    def test_processes(self):
        with patch.object(Path, "read_text", return_value="11 12\n"):
            self.assertEqual(run.processes(10), [10, 11, 12])
        statuses = [Path(f"/proc/{pid}/status") for pid in (11, 12, 13, 14)]
        with (patch.object(Path, "stat"),
              patch.object(Path, "glob", return_value=statuses),
              patch.object(Path, "read_text", side_effect=[
                  FileNotFoundError(), "PPid:\t10\n", "PPid:\t10\n",
                  "PPid:\t100\n", ProcessLookupError()])):
            self.assertEqual(run.processes(10), [10, 11, 12])


class Replay(unittest.TestCase):
    def test_coverage(self):
        from bench.scale.c17 import SERVERS, summarize

        rows = [dict(case=case, trial=trial, server=server, body_bytes=size, connections=count,
                     requests=requests, rps=trial, cpu_us_per_request=1, p99_us=1, end_kib=1)
                for case, (size, count, _, requests) in run.CASES.items()
                for trial in (3, 1, 2) for server in SERVERS]
        self.assertEqual(summarize(rows, 3)[0][2], 2)
        partial = [row for row in rows if row["server"] != "Rattle"]
        with self.assertRaisesRegex(ValueError, "missing"):
            summarize(partial, 3)
        self.assertEqual(len(summarize(partial, 3, SERVERS[:-1])), 5 * len(run.CASES))
        for change in (rows[1], dict(rows[0], requests=1), dict(rows[0], p99_us="nan")):
            with self.assertRaises(ValueError):
                summarize([change, *rows[1:]], 3)

    def test_archives(self):
        from bench.scale.c17 import SERVERS, summarize
        from bench.scale.c17_pair import paired_changes
        from bench.scale.c17_trial import CASES, NAMES

        def rows(name):
            with Path(__file__).with_name(f"c17-{name}.csv").open(newline="") as stream:
                return list(csv.DictReader(stream))

        for name in ("sendmsg", "watch", "handoff", "window", "window-long"):
            with self.subTest(name=name):
                summarize(rows(name), 5, NAMES, CASES)
        for name, servers in [
            ("partial", SERVERS[:-1]), ("reuse", SERVERS[:-1]),
            ("date", ("C17", *run.NGINX)), ("pools", (*run.C_POOLS, *run.NGINX)),
        ]:
            with self.subTest(name=name):
                summarize(rows(name), 3, servers)
        for name, pairs in [("quiet", 2), ("reset", 2), ("batch", 2),
                            ("level", 2), ("level-repeat", 3), ("hardening", 4),
                            ("hardening-repeat", 4), ("hardening-identical", 4)]:
            with self.subTest(name=name):
                self.assertEqual(len(list(paired_changes(rows(name), pairs))), 3)

    def test_trial_warmup(self):
        from bench.scale.c17_trial import CASES, workload

        for case in CASES:
            self.assertEqual(workload(case, False), run.CASES[case])
            size, count, _, requests = run.CASES[case]
            warmup = 20_000 if case == "1 MiB" else 500_000
            self.assertEqual(workload(case, True), (size, count, warmup, requests))

    def test_order(self):
        from bench.scale.c17_pair import CASES, paired_changes, replay

        rows = [dict(case=case, trial=trial, server=label, body_bytes=3,
                     connections=run.CASES[case][1], requests=40000, rps=1,
                     cpu_us_per_request=1, p99_us=1, end_kib=1)
                for trial in (1, 2) for case in CASES
                for label in (("before", "after") if trial == 1 else ("after", "before"))]
        self.assertEqual(len(replay(rows, 1)), 6)
        for wrong in (rows[:-1], rows[:2][::-1] + rows[2:]):
            with self.assertRaisesRegex(ValueError, "launch order"):
                replay(wrong, 1)
        # Round two launches the changed binary first. Keep the direction
        # after/before even when the slower round has a much larger baseline.
        rows[1]["rps"] = 2
        rows[6]["rps"], rows[7]["rps"] = 50, 100
        self.assertEqual(next(paired_changes(rows, 1)), ("3 B", 1, 0.25, 0, 0))
