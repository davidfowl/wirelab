"""Retain the two opposite CPU outcomes and check strict admission separately."""
from contextlib import redirect_stdout
import gzip
from io import StringIO
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

from . import move_aligned as trial, move_replay as check

HERE = check.HERE


class Aligned(unittest.TestCase):
    def test_orders(self):
        tool = os.environ.get("VIGIL", check.MODEL.parents[2] / "vigil/bin/vigil")
        for reverse in (False, True):
            name = "move-aligned-reverse" if reverse else "move-aligned"
            path = HERE / (name + ".jsonl")
            with TemporaryDirectory() as tmp, redirect_stdout(StringIO()):
                trace = Path(tmp) / "observed.trace"
                self.assertEqual(check.replay(path, reverse, trace, trial.PINS), 0)
                self.assertEqual(trace.read_bytes(), (HERE / (name + ".trace")).read_bytes())
                result = subprocess.run([tool, "judge", check.MODEL, trace, "--unit", "ms"],
                                        capture_output=True, text=True, timeout=30)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            rows = list(map(json.loads, path.read_text().splitlines()))
            self.assertEqual(len(rows), 12)
            cpu = {(r["n"], r["delay"], r["arm"]): r["server_ns"] for r in rows}
            # Regression on these captures only. Do not assume an ordering on a fresh host.
            for n, delay, arm in check.capture.order(False, trial.PINS):
                if arm == "aligned":
                    self.assertEqual(cpu[n, delay, arm] > cpu[n, delay, "release"], reverse)

    def test_controls(self):
        rows = list(map(json.loads, (HERE / "move-aligned.jsonl").read_text().splitlines()))
        order = check.capture.order(False, trial.PINS)
        with self.assertRaisesRegex(ValueError, "case"):
            check.assess(rows[1], order[0], trial.PINS)
        with self.assertRaisesRegex(ValueError, "announced return"):
            check.assess(dict(rows[1], announced=False), order[1], trial.PINS)
        # Shift the silent waiter's verified reply and all later marks together.
        r = rows[3]
        for duration, status in ((check.LIMIT - 1, 0), (check.LIMIT, 1)):
            delta = duration - (r["received"] - r["start"])
            rows[3] = dict(r, received=r["received"] + delta, end=r["end"] + delta,
                           checks=[t + delta for t in r["checks"]])
            with TemporaryDirectory() as tmp, redirect_stdout(StringIO()):
                path = Path(tmp) / "sample.jsonl"
                path.write_text("\n".join(map(json.dumps, rows)))
                self.assertEqual(check.replay(path, False, pins=trial.PINS), status)

    def test_split(self):
        for reverse, misses in ((False, [0, 1, 2, 9]), (True, [1, 2, 3, 6, 9, 10])):
            suffix = "-reverse" if reverse else ""
            path = HERE / ("move-aligned-split" + suffix + ".jsonl.gz")
            pins = trial.gate.public.pins(trial.PINS["aligned"])
            with redirect_stdout(StringIO()):
                self.assertEqual(trial.gate.dispatch.replay(path, reverse, pins), 1)
            with gzip.open(path) as stream:
                rows = list(map(json.loads, stream))
            self.assertEqual([i for i, r in enumerate(rows) if not r["passed"]], misses)
            for i in misses:
                if "trace" in rows[i]:
                    timing = trial.gate.dispatch.path(rows[i]["trace"])
                    self.assertLess(timing["floor"], check.LIMIT)
                    self.assertGreater(timing["elapsed"] - timing["tail"], check.LIMIT)

    def test_pause(self):
        for reverse in (False, True):
            path = HERE / ("move-pause-reverse.jsonl" if reverse else "move-pause.jsonl")
            with redirect_stdout(StringIO()):
                self.assertEqual(check.replay(path, reverse, pins=trial.PINS, pause=True), 0)
            rows = list(map(json.loads, path.read_text().splitlines()))
            original = rows[0]
            for changes, reason in (
                (dict(quiet=7), "quiet interval"),
                (dict(finish_ns=original["begin_ns"] + 200 * check.MS - 1), "quiet interval"),
                (dict(pause_server_ns=original["server_ns"] + 1), "pause costs"),
            ):
                rows[0] = dict(original, **changes)
                with TemporaryDirectory() as tmp, self.assertRaisesRegex(ValueError, reason):
                    edited = Path(tmp) / "sample.jsonl"
                    edited.write_text("\n".join(map(json.dumps, rows)))
                    check.replay(edited, reverse, pins=trial.PINS, pause=True)
