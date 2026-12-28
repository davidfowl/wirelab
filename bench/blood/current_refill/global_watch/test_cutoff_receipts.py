from copy import deepcopy
import gzip
import json
from pathlib import Path
import subprocess
import unittest

from . import cutoff_receipts as replay

HERE = Path(__file__).parent


def rows(name):
    with gzip.open(HERE / (name + ".jsonl.gz"), "rt") as stream:
        return list(map(json.loads, stream))


class Receipts(unittest.TestCase):
    def test_boundary(self):
        for expected, times in (
            ("not attempted", (10, 10, 10, 10)),
            ("not received", (8, 10, 10, 11)),
            ("uncertain", (8, 9, 10, 11)),
            ("received", (8, 9, 9, 10)),
            ("verified", (8, 9, 9, 9)),
        ):
            self.assertEqual(replay.phase(10, *times), expected)

    def test_verdicts(self):
        self.assertEqual(replay.replay(HERE / "cutoff-receipts.jsonl.gz", False), 0)
        self.assertEqual(replay.replay(HERE / "cutoff-receipts-reverse.jsonl.gz", True), 1)
        reverse = rows("cutoff-receipts-reverse")
        self.assertEqual([r["passed"] for r in reverse], [False] * 3)
        self.assertEqual([replay.analyze(r)[0] for r in reverse], [18, 35, None])
        for r in reverse[:2]:
            self.assertEqual(replay.analyze(r)[1], {"not attempted": 7, "not received": 1})
        for row in reverse:
            t = row["trace"]
            _, (earliest, _) = replay.observations(t)
            self.assertGreaterEqual(earliest - t["waiter"]["start"], replay.cutoff.END)

    def test_savings(self):
        for row, limit in zip(rows("cutoff-receipts-reverse")[:2], [882, 368], strict=True):
            t = row["trace"]
            paths = replay.savings(t, replay.observations(t)[0])
            for per_mille in (limit, limit + 1):
                inputs = [f"{attempt},{total},{per_mille}" for attempt, total in paths]
                run = subprocess.run(["lean", "-DwarningAsError=true", "--run", HERE / "Savings.lean",
                                      *inputs], capture_output=True, text=True)
                if per_mille == limit:
                    self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
                else:
                    self.assertNotEqual(run.returncode, 0)
                    self.assertIn("excluded saving could be sufficient", run.stdout + run.stderr)

    def test_paths(self):
        for suffix in ("", "-reverse"):
            for row in rows("cutoff-receipts" + suffix):
                _, _, estimates = replay.analyze(row)
                t = row["trace"]
                # Independently add just the time from receipt to the
                # next send plus the signed time to the first follow-up.
                kept = []
                for c, pairs in zip(t["clients"], replay.observations(t)[0], strict=True):
                    first = c["sends"][1] - t["waiter"]["start"]
                    kept.append([first + sum(attempt - pair[k] for attempt, pair in
                                             zip(c["sends"][2:], pairs[:-1], strict=True))
                                 for k in (1, 0)])
                self.assertEqual(estimates, tuple(map(min, zip(*kept, strict=True))))

    def test_previous_marked_miss(self):
        # Ignore server marks to check the independent client-only classification.
        row = rows("receipt-budget-reverse")[0]
        lost, counts, _ = replay.analyze(row)
        self.assertEqual(lost, 30)
        self.assertEqual(counts, {"received": 5, "not attempted": 3})
        self.assertFalse(row["passed"])

    def test_observations(self):
        original = rows("cutoff-receipts")[0]["trace"]
        for case in ("short", "extra", "clock"):
            t = deepcopy(original)
            c = t["clients"][0]
            packets = t["packets"][str(c["port"])]
            if case == "short":
                packets.pop()
            elif case == "extra":
                t["packets"]["other"] = []
            else:
                lo, hi = replay.stamps.offsets(t["before"], t["after"])
                self.assertLess(lo, hi)
                packets[1] = c["sends"][1] + lo
                packets[2] = c["verified"][1] + hi
            with self.subTest(case=case), self.assertRaises(ValueError):
                replay.observations(t)
