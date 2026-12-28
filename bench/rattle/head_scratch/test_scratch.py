"""Keep the native wire and branch checks sensitive to plausible control changes."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import unittest

from .check import replay

HERE = Path(__file__).parent


class Scratch(unittest.TestCase):
    def setUp(self):
        self.rows = [json.loads(line) for line in (HERE/"wire.jsonl").read_text().splitlines()]
        self.events = self.rows[1]["events"]

    def run_check(self):
        with redirect_stdout(StringIO()):
            replay(map(json.dumps, self.rows))

    def reject(self, name):
        with self.assertRaisesRegex(ValueError, name):
            self.run_check()

    def test_preserve_wrong_expectation(self):
        # The first fixture undercounted the trailer response length.
        self.rows = [json.loads(line) for line in (HERE/"first.jsonl").read_text().splitlines()]
        self.reject("EOF")

    def test_positive(self):
        self.run_check()

    def test_release_before_resume(self):
        i = next(i for i, e in enumerate(self.events) if e.startswith("resume "))
        self.events.insert(i, "save 128 0")
        self.reject("resume")

    def test_missing_resume(self):
        self.events[:] = [e for e in self.events if not e.startswith("resume ")]
        self.reject("resume")

    def test_changed_offset(self):
        i = next(i for i, e in enumerate(self.events) if e.startswith("resume "))
        self.events[i] = self.events[i].replace("resume 13 ", "resume 0 ")
        self.reject("resume")

    def test_lost_retained_capacity(self):
        self.events[2] = "begin 200 0 0"
        self.reject("take")

    def test_dirty_return(self):
        self.events[1] = self.events[1][:-1] + "7"
        self.reject("retain")

    def test_oversize(self):
        i = next(i for i, e in enumerate(self.events) if e.startswith("discard "))
        self.events[i] = "save 2048 0"
        self.reject("oversize")

    def test_wrong_build(self):
        self.rows[1]["sha256"] = self.rows[0]["sha256"]
        self.reject("pin")

    def test_missing_tail(self):
        self.rows[0]["responses"][6][2] = self.rows[0]["responses"][6][2][:-2]
        self.reject("wire")

    def test_order(self):
        self.rows[0]["responses"][1:3] = self.rows[0]["responses"][2:0:-1]
        self.reject("wire")

    def test_connection_close(self):
        self.rows[0]["eof"][1] = False
        self.reject("EOF")
