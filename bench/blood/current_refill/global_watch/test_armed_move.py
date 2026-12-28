"""Replay both orders without hiding a failed admission behind lower timer CPU."""
from contextlib import redirect_stdout
import gzip
from io import StringIO
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

from . import cutoff, first_idle, full, held_prefix as held, move_replay, skew, vacancy_gate

HERE = move_replay.HERE
STORE = "a708e9fe144aad13654dfdef367ca3f6663ec1a6f36bf57a925361cf04e5114b"


class ArmedMove(unittest.TestCase):
    def test_short_waves(self):
        tool = os.environ.get("VIGIL", move_replay.MODEL.parents[2] / "vigil/bin/vigil")
        for reverse in (False, True):
            for stem, replay in (("armed-move", move_replay.replay), ("armed-move-held", held.replay)):
                name = stem + ("-reverse" if reverse else "")
                path = HERE / (name + ".jsonl")
                with TemporaryDirectory() as tmp, redirect_stdout(StringIO()):
                    trace = Path(tmp) / "observed.trace"
                    self.assertEqual(replay(path, reverse, trace=trace, pins=held.MOVE), 0)
                    self.assertEqual(trace.read_bytes(), (HERE / (name + ".trace")).read_bytes())
                    result = subprocess.run([tool, "judge", move_replay.MODEL, trace, "--unit", "ms"],
                                            capture_output=True, text=True, timeout=30)
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_controls(self):
        row = json.loads((HERE / "armed-move-held.jsonl").read_text().splitlines()[0])
        for changes, reason in (
            (dict(announced=False), "unannounced close"),
            (dict(sha256=held.PINS["armed"]), "identity"),
            (dict(survivors=6), "incomplete"),
            (dict(verified=row["start"] + 1_000_000_000), "deadline"),
        ):
            with self.subTest(reason=reason), self.assertRaisesRegex(ValueError, reason):
                held.validate(dict(row, **changes), "1", "release", held.MOVE)

    def test_capacity(self):
        with redirect_stdout(StringIO()):
            self.assertEqual(first_idle.replay(HERE / "armed-move-idle.jsonl", held.MOVE["armed"]), 0)
            with (HERE / "armed-move-full.jsonl").open() as stream:
                self.assertEqual(full.replay(stream, STORE, False), 0)
            with (HERE / "armed-move-skew.jsonl").open() as stream:
                self.assertEqual(skew.replay(stream, STORE), 0)

    def test_split(self):
        pins = vacancy_gate.public.pins(held.MOVE["armed"])
        for suffix, misses, rounds in (
            ("", [2, 4, 5, 6, 9], [38, None]),
            ("-reverse", [0, 2, 3, 6, 7, 10, 11], [13, 29, 13, 31]),
        ):
            path = HERE / ("armed-move-split" + suffix + ".jsonl.gz")
            with redirect_stdout(StringIO()):
                self.assertEqual(vacancy_gate.dispatch.replay(path, bool(suffix), pins), 1)
            with gzip.open(path) as stream:
                rows = list(map(json.loads, stream))
            self.assertEqual([i for i, r in enumerate(rows) if not r["passed"]], misses)
            samples = [cutoff.inspect(rows[i]) for i in misses if "trace" in rows[i]]
            self.assertEqual([lost for _, lost in samples], rounds)
            cutoff.cross_check(samples)

    def test_close_before_deadline(self):
        # The earliest final attempt was also the only closing reply.
        with gzip.open(HERE / "armed-move-split.jsonl.gz") as stream:
            trace = list(map(json.loads, stream))[9]["trace"]
        owners = trace["clients"]
        start = trace["waiter"]["start"]
        deadline = start + move_replay.LIMIT
        self.assertEqual(sum(c["sends"][-1] < deadline for c in owners), 3)
        self.assertEqual([i for i, c in enumerate(owners) if c.get("announced")], [6])
        donor = min(owners, key=lambda c: c["sends"][-1])
        self.assertIs(donor, owners[6])
        self.assertEqual(donor["announced"], [40])
        self.assertEqual([number for number, _ in donor["reconnected"]], [40])
        self.assertTrue(move_replay.ordered([
            donor["sends"][-1], donor["sent"][-1], donor["verified"][-1],
            deadline - 1, trace["waiter"]["received"], donor["replies"][-1]]))
