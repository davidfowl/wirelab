"""Reject work that reply-only checks miss."""
from contextlib import redirect_stdout
from io import StringIO
from unittest import TestCase
from unittest.mock import patch

from . import run


class Resume(TestCase):
    def setUp(self):
        self.rows = run.replay.archive(run.HERE)
        self.line = self.rows[4]

    def test_default_report(self):
        with redirect_stdout(StringIO()) as output:
            run.report(run.HERE)
        self.assertEqual(len(output.getvalue().splitlines()), 16)

    def test_archived(self):
        run.check(self.rows)
        self.assertEqual(b"".join(run.aligned()), b"".join(run.observe.CASES["limit"][0]))

    def test_forget(self):
        self.line["events"] = self.rows[8]["events"]
        with self.assertRaisesRegex(ValueError, "restored cursor"):
            run.check(self.rows)

    def test_recopy(self):
        self.line["events"] = self.rows[12]["events"]
        with self.assertRaisesRegex(ValueError, "handoff copy"):
            run.check(self.rows)

    def test_first_copy(self):
        self.line["events"][0][9] = 0
        with self.assertRaisesRegex(ValueError, "handoff copy"):
            run.check(self.rows)

    def test_full_block_probe(self):
        self.line["events"][26][10] = 64
        with self.assertRaisesRegex(ValueError, "probe capacity"):
            run.check(self.rows)

    def test_consistent_wrong_layout(self):
        for row in self.rows[4:8]:
            for event in row["events"]:
                event[7:9] = [1, 1]
        with self.assertRaisesRegex(ValueError, "layout"):
            run.check(self.rows)

    def test_receive_split(self):
        self.line["events"][0][5] += 1
        with self.assertRaisesRegex(ValueError, "receive split"):
            run.check(self.rows)

    def test_guard_binary(self):
        data = run.timing.archive(run.HERE)
        for rows in data.values():
            for row in rows:
                if run.timing.BUILD[row["arm"]] == "cursor":
                    row["binary"] = "a" * 64
        with patch.object(run.timing, "archive", return_value=data):
            with self.assertRaisesRegex(ValueError, "guard build"):
                run.measurements(run.HERE)

    def test_deadline(self):
        data = run.measurements(run.HERE)
        for rows in data.values():
            for row in rows:
                if row["case"] == "fragments":
                    row["periods"][0][1] = run.timing.TARGET
                    with self.assertRaisesRegex(ValueError, "probe"):
                        run.timing.check(data, run.PINS)
                    return
        self.fail("no fragments")
