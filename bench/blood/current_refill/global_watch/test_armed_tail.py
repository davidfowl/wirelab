"""Require observations in both directions. Client close return can lag server release."""
from contextlib import redirect_stdout
from copy import deepcopy
from io import BytesIO, StringIO
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

from . import armed_tail as tail

HERE, MODEL = tail.seat.HERE, tail.seat.MODEL
VIGIL = os.environ.get("VIGIL", MODEL.parents[2] / "vigil/bin/vigil")


class ArmedTail(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.orders = [list(tail.seat.records(HERE / (name + ".jsonl.gz"), reverse, tail.capture.PINS))
                      for name, reverse in (("armed-tail", False), ("armed-tail-reverse", True))]

    def test_replay(self):
        for reverse, name, misses in ((False, "armed-tail", 3), (True, "armed-tail-reverse", 2)):
            with TemporaryDirectory() as tmp, redirect_stdout(StringIO()):
                path = Path(tmp) / "saved.trace"
                self.assertEqual(tail.replay(HERE / (name + ".jsonl.gz"), reverse, path), 1)
                self.assertEqual(path.read_bytes(), (HERE / (name + ".trace")).read_bytes())
                result = subprocess.run([VIGIL, "judge", MODEL, path, "--unit", "ms"],
                                        capture_output=True, text=True, timeout=30)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual(result.stdout.count("violates admission (as recorded)"), misses)

    def test_atomic_step(self):
        # Without an intermediate state, count invariants miss swapped events.
        text = MODEL.read_text()
        point = "    mark peer_eof(1)\n    yield"
        self.assertEqual(text.count(point), 1)
        with TemporaryDirectory() as tmp:
            mutant = Path(tmp) / MODEL.name
            mutant.write_text(text.replace(point, "    mark peer_eof(1)"))
            result = subprocess.run([VIGIL, "check", mutant], text=True, capture_output=True, timeout=30)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("expected a violation of read_direction, and every schedule satisfied it",
                          result.stdout + result.stderr)

    def test_tails(self):
        self.assertEqual([sum(r["passed"] for r, _, _ in cases) for cases in self.orders], [2, 1])
        windows = []
        for cases in self.orders:
            for r, parts, view in cases:
                paths = tail.clients(r)
                if view:
                    self.assertEqual(view.first >= view.start + 10**9, not r["passed"])
                    *_, close_end, eof, freed, accepted, received = tail.vector(view, paths)
                    windows.append((eof < close_end, freed < close_end, received < close_end))
        self.assertEqual(tuple(map(sum, zip(*windows))), (4, 3, 1))
        r, parts, view = self.orders[1][-1]
        self.assertIsNone(view)
        self.assertFalse(r["passed"])
        self.assertLess(parts["elapsed"] - parts["tail"], 10**9)
        first, second = sorted(tail.clients(r).values())
        self.assertLess(first[-1], r["trace"]["waiter"]["start"] + 10**9)
        self.assertLess(r["trace"]["waiter"]["received"], second[0])

    def test_client_checks(self):
        original = self.orders[0][0][0]
        for i, value in ((0, original["reads"][1][0]), (1, 0), (2, 0), (3, 1)):
            row = deepcopy(original)
            row["reads"][0][i] = value
            with self.assertRaisesRegex(ValueError, "EOF"):
                tail.clients(row)
        row = deepcopy(original)
        row["closes"].append(row["closes"][0])
        with self.assertRaisesRegex(ValueError, "closes"):
            tail.clients(row)

    def test_body_and_end(self):
        class Peer:
            def getsockname(self):
                return "127.0.0.1", 20001
        observations = []
        reader = tail.capture.Reader(BytesIO(b"Hello World!extra"), Peer(), observations)
        self.assertEqual(reader.read(12), b"Hello World!")
        self.assertFalse(observations)
        self.assertEqual(reader.read(), b"extra")
        self.assertEqual(observations[0][-1], 5)

    def test_lean_boundaries(self):
        def run(*vectors):
            return subprocess.run(["lean", "-DwarningAsError=true", "--run", HERE / "ArmedTail.lean",
                                   *(",".join(map(str, v)) for v in vectors)],
                                  text=True, capture_output=True, timeout=30)
        deadline = 1_000_000_001
        rows = [[1, 2, 3, 4, 5, deadline+2, 6, 7, 8, deadline-1],
                [1, 2, 3, 4, 5, 6, 7, 8, 9, deadline],
                [1, 2, 3, 4, 5, 6] + [deadline] * 4]
        result = run(*rows)
        self.assertEqual(result.stdout.splitlines(), ["timely", "lateReply", "lateEOF"])
        self.assertEqual(result.returncode, 0, result.stderr)
        invalid = run([1, 2, 3, 4, 6, 7, 5, 8, 9, deadline])
        self.assertNotEqual(invalid.returncode, 0)
        self.assertIn("unordered tail marks", invalid.stderr)
