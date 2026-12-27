"""Replay the four rotations and check the assumptions behind phase attribution."""
from copy import deepcopy
from pathlib import Path
import shutil
import subprocess
import unittest

from .capture import on_time
from .report import CASES, Event, check, phases, read

HERE = Path(__file__).resolve().parent


class Dispatch(unittest.TestCase):
    def setUp(self):
        self.rows = read(HERE / "first.jsonl.gz")

    def test_complete(self):
        hashes = {}
        for case in CASES:
            rows = read(HERE / f"{case}.jsonl.gz")
            check(rows, case, hashes)
            self.assertTrue(all(on_time(r) for r in rows))
        self.assertEqual(len(hashes), 4)

    def test_strict_deadline(self):
        self.assertTrue(on_time(dict(start=11, end=1_000_000_010)))
        self.assertFalse(on_time(dict(start=11, end=1_000_000_011)))

    def test_copied_trial(self):
        one, two, *_ = [r for r in self.rows if r["arm"] == "ordinary"]
        two.update(deepcopy(one), round=2)
        with self.assertRaisesRegex(ValueError, "overlapping trials"):
            check(self.rows, "first", {})

    def test_alias(self):
        rows = read(HERE / "keys.jsonl.gz")
        rows[0]["key"] = "/item2"
        with self.assertRaisesRegex(ValueError, "wrong key"):
            check(rows, "keys", {})

    def test_swap_executable(self):
        hashes = {}
        check(self.rows, "first", hashes)
        rows = read(HERE / "keys.jsonl.gz")
        rows[0]["binary"] = hashes["ordinary"]
        with self.assertRaisesRegex(ValueError, "changed build"):
            check(rows, "keys", hashes)

    def test_reused_slot(self):
        events = self.rows[3]["events"]
        events[0][0] = events[1][0]
        with self.assertRaisesRegex(ValueError, "active slot"):
            check(self.rows, "first", {})

    def test_unfinished(self):
        self.rows[1]["drained"] = False
        with self.assertRaisesRegex(ValueError, "incomplete trial"):
            check(self.rows, "first", {})

    def test_overlapping_lock_sections(self):
        events = self.rows[3]["events"]
        events[1][2:] = events[0][2:]
        with self.assertRaisesRegex(ValueError, "one mutex"):
            check(self.rows, "first", {})

    def test_no_early_completion(self):
        row = self.rows[3]
        event = next(e for e in row["events"] if e[-1] and e[-2] < row["end"])
        event[-1] = 0
        with self.assertRaisesRegex(ValueError, "before drain"):
            phases(row)

    def test_client_wins_race(self):
        rows = read(HERE / "immediate.jsonl.gz")
        for row in self.rows + rows:
            if row["events"]:
                probe, = [Event(*e) for e in row["events"] if e[1] == 5]
                if probe.sent > row["end"]:
                    self.assertEqual(phases(row)["tail"], 0)
                    self.assertEqual(phases(row)["send"], row["end"] - probe.sending)
                    return
        self.fail("no client completion before send return")

    @unittest.skipUnless(shutil.which("lean"), "requires Lean 4")
    def test_lean(self):
        windows, results = [], []
        for case in CASES:
            for row in read(HERE / f"{case}.jsonl.gz"):
                if not row["events"]:
                    continue
                events = [Event(*e) for e in row["events"]]
                q, = [e for e in events if e.size == 5]
                copies = sorted((e.copying, e.copied) for e in events if e.size != 5)
                operands = [q.ask, q.got] + [n for pair in copies for n in pair]
                windows.append(",".join(map(str, operands)))
                results.append(phases(row)["overlap"])
        self.assertEqual(len(windows), 64)
        output = subprocess.check_output(
            ["lean", "-DwarningAsError=true", "--run", HERE / "Overlap.lean", *windows], text=True)
        self.assertEqual(list(map(int, output.splitlines())), results)
