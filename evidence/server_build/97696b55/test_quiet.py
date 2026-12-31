"""An unnamed rustc test failure must stop verification even for a changed program."""
from pathlib import Path
from runpy import run_path
from subprocess import CompletedProcess
from unittest import TestCase

runner = run_path(str(Path(__file__).resolve().parents[2] / "check-quiet-connections.py"))
waiting, dripping = runner["REMEMBERS"], runner["DRIPS"]
result = runner["unit_result"]


def report(test, code, body="", stderr="", status="FAILED"):
    text = f"running 1 test\ntest room::{test} ... {status}\n{body}"
    return CompletedProcess([], code, text, stderr)


class Quiet(TestCase):
    def test_exact_success(self):
        self.assertIsNone(result(waiting, report(waiting, 0, status="ok")))
        for run in (report(dripping, 0, status="ok"), report(waiting, 0, status="ignored"),
                    CompletedProcess([], 0, "running 11 tests", "")):
            with self.assertRaises(AssertionError):
                result(waiting, run)

    def test_unrecognized_exit_retains_name_and_location_only(self):
        for stream in ("body", "stderr"):
            detail = "thread panicked at src/room.rs:123:45:\nchild output"
            with self.assertRaises(AssertionError) as error:
                result(dripping, report(dripping, 101, **{stream: detail}))
            self.assertIn(f"{dripping}: unexpected exit 101", str(error.exception))
            self.assertIn("src/room.rs:123:45", str(error.exception))
            self.assertNotIn("child output", str(error.exception))

    def test_only_an_expected_panic_counts(self):
        panic = "thread panicked at src/room.rs:123:45:\n"
        for test, other in ((waiting, dripping), (dripping, waiting)):
            text = panic + runner["COMPLAINTS"][test] + "fixture"
            self.assertTrue(result(test, report(test, 101, text)))
            for run in (report(test, -9, text), report(test, 101, text, panic),
                        report(test, 101, panic + runner["COMPLAINTS"][other]),
                        report(other, 101, text)):
                with self.assertRaises(AssertionError):
                    result(test, run)
