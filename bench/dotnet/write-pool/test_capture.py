"""Challenge build and launch identities across an entire paired run."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import tempfile
from unittest import TestCase

import run
from test_run import sample


class Capture(TestCase):
    def setUp(self):
        self.rows = [sample(case) for case in run.cases()]
        for row in self.rows:
            if row["pooled"]:
                row["hashes"]["Http11.dll"] = "c" * 64

    def replay(self):
        with tempfile.TemporaryDirectory() as tmp, redirect_stdout(StringIO()):
            path = Path(tmp) / "log"
            path.write_text("".join(json.dumps(r) + "\n" for r in self.rows))
            return run.replay(path)

    def test_pair_order(self):
        cases = list(run.cases())
        self.assertEqual(len(cases), 64)
        self.assertEqual(len(set(cases)), 64)
        first = {}
        for a, b in zip(cases[::2], cases[1::2], strict=True):
            self.assertEqual(a[:-1], b[:-1])
            self.assertIsNot(a[-1], b[-1])
            first.setdefault(a[1:-1], []).append(a[-1])
        self.assertEqual(len(first), 8)
        for order in first.values():
            self.assertEqual(sum(order), 2)
        self.assertEqual(self.replay(), self.rows)

    def test_dropped_launch(self):
        self.rows.pop()
        with self.assertRaises(ValueError):
            self.replay()

    def test_replaced_pair(self):
        self.rows[-2:] = self.rows[:2]
        with self.assertRaises(ValueError):
            self.replay()

    def test_different_consumer(self):
        for row in self.rows:
            if row["pooled"]:
                row["hashes"]["Probe.dll"] = "d" * 64
        with self.assertRaises(ValueError):
            self.replay()

    def test_unchanged_library(self):
        for row in self.rows:
            row["hashes"]["Http11.dll"] = "b" * 64
        with self.assertRaises(ValueError):
            self.replay()

    def test_drift(self):
        self.rows[-1]["hashes"]["Http11.dll"] = "e" * 64
        with self.assertRaises(ValueError):
            self.replay()

    def test_duplicate_capture(self):
        with self.assertRaisesRegex(ValueError, "duplicate capture"):
            run.compare([self.replay(), self.replay()])

    def test_rebuild_drift(self):
        first = self.replay()
        # Each capture is internally consistent. Only a comparison can
        # catch replacing both copies of the consumer between runs.
        for row in self.rows:
            row["hashes"]["Probe.dll"] = "d" * 64
        with self.assertRaisesRegex(ValueError, "builds differ"):
            run.compare([first, self.replay()])

    def test_independent_measurements(self):
        first = self.replay()
        self.rows[0]["observed"]["cpuMs"] += 1
        with redirect_stdout(StringIO()) as output:
            run.compare([first, self.replay()])
        self.assertIn("combined pooled 65536 body {'calls': 1280,", output.getvalue())

    def test_lean_rejects_impossible_overlap(self):
        # Bypass verify to exercise Lean's independent arithmetic check.
        row = sample((0, 65536, 0, 1, True))
        row["observed"]["stats"]["body"].update(suspended=10, awaits=10,
                                                  migrated=7, reused=6, reusedMigrated=2)
        with self.assertRaisesRegex(ValueError, "decide"):
            run.prove([row])
