"""Reject false comparisons even if aggregate counts appear plausible."""
from contextlib import redirect_stdout
from copy import deepcopy
import io
import subprocess
from unittest import TestCase

from . import late, report
from .capture import HERE, validate


class Replay(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pins, cls.rows = late.read(HERE / "trials.jsonl")
        other, cls.uploads = late.read(HERE / "late.jsonl")
        if not other == cls.pins == report.archive():
            raise ValueError("different builds")

    def test_comparable(self):
        groups = report.check(self.pins, self.rows)
        self.assertEqual(len(groups), 54)
        self.assertEqual(sum(g["checked"] for g in groups), 864000)
        self.assertEqual(sum(g["final_checked"] for g in groups), 54000)
        self.assertEqual(len(late.validate(self.pins, self.uploads)), 72)

    def test_independent_repeat(self):
        pins, rows = late.read(HERE / "confirm.jsonl")
        self.assertEqual(pins, self.pins)
        first = late.validate(self.pins, self.uploads)
        second = late.validate(pins, rows)
        self.assertFalse({g["wall_ns"] for g in first.values()} & {g["wall_ns"] for g in second.values()})

    def test_aborted_capture(self):
        pins, rows = late.read(HERE / "incomplete.jsonl")
        self.assertEqual(pins, self.pins)
        self.assertEqual(rows[-1]["failed"], "shutdown_ENOTCONN")
        self.assertIsNone(rows[-1]["size"])

    def test_client_shutdown_failure(self):
        rows = deepcopy(self.uploads)
        rows[1]["groups"][1]["outcomes"] = {"complete": 199, "shutdown_ENOTCONN": 1}
        with redirect_stdout(io.StringIO()) as output:
            late.summarize(late.validate(self.pins, rows))
        self.assertIn("FAILED client close", output.getvalue())
        self.assertNotIn("256 cpu_ns", output.getvalue())
        self.assertIn("8193 cpu_ns", output.getvalue())

    def test_wrong_build(self):
        for key, value in (("small/Apps.dll", "0" * 64),
                           ("small/Http11.dll", self.pins["stock/Http11.dll"]),
                           ("small/Store", self.pins["stock/Store"])):
            with self.subTest(key=key), self.assertRaises(ValueError):
                validate({**self.pins, key: value})

    def test_timing(self):
        for label, mutate in (
            ("missing repeat", lambda rows: rows.pop()),
            ("relabel", lambda rows: rows[0].update(arm="small")),
            ("wrong host", lambda rows: rows[1].update(binary=rows[0]["binary"])),
            ("redial", lambda rows: rows[0]["cycles"][0].update(final_checked=999)),
            ("overcharge", lambda rows: rows[0]["cycles"][1].update(close_cpu_ns=1)),
        ):
            rows = deepcopy(self.rows)
            mutate(rows)
            with self.subTest(label=label), self.assertRaises(ValueError):
                report.check(self.pins, rows)

    def test_late_input(self):
        for label, mutate in (
            ("partial", lambda rows: rows[0]["groups"].pop()),
            ("wrong order", lambda rows: rows[0]["groups"].reverse()),
            ("missing outcome", lambda rows: rows[0]["groups"][1].update(outcomes={"complete": 199})),
            ("missing response", lambda rows: rows[1]["groups"][0].update(checked=199)),
            ("lost clock", lambda rows: rows[0]["groups"][1].update(cpu_ns=0)),
            ("open socket", lambda rows: rows[0]["groups"][1].update(drained=1)),
            ("cpu conflict", lambda rows: rows[0].update(driver_cpus=[1])),
            ("wrong host", lambda rows: rows[1].update(binary=rows[0]["binary"])),
        ):
            rows = deepcopy(self.uploads)
            mutate(rows)
            with self.subTest(label=label), self.assertRaises(ValueError):
                late.validate(self.pins, rows)

    def test_lean_rejects_incomplete_or_impossible_reads(self):
        for trace in ("256 256 256", "256 257 257 0", "256 1 0 1 0", "8192 8193 8192 0"):
            with self.subTest(trace=trace):
                result = subprocess.run(["lean", "-DwarningAsError=true", "--run", HERE / "Window.lean"],
                                        input=trace + "\n", capture_output=True, text=True, timeout=60)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("invalid drain trace", result.stderr + result.stdout)
