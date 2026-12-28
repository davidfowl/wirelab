"""Challenge handover identity and chronology separately from HTTP success."""
from contextlib import redirect_stdout
from copy import deepcopy
from io import StringIO
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

from . import turnover_seat as seat


class Turnover(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cases = [list(seat.records(seat.HERE / (name + ".jsonl.gz"), reverse))
                     for name, reverse in (("seat", False), ("seat-reverse", True))]

    def test_deadline(self):
        # All eight misses here are already late before any last suffix.
        self.assertEqual([sum(r["passed"] for r, _, _ in rows) for rows in self.cases], [1, 3])
        self.assertEqual(sum(p["floor"] >= 10**9 for rows in self.cases for _, p, _ in rows), 3)
        for rows in self.cases:
            for row, parts, view in rows:
                self.assertEqual(row["passed"], parts["elapsed"] - parts["tail"] < 10**9)
                if view:
                    self.assertEqual(view.old_seat, view.new_seat)
                    intervals = [(a, b) for _, a, b in row["closes"] if a == view.closing]
                    self.assertEqual(len(intervals), 1)
                    self.assertLessEqual(view.eof, intervals[0][1])
        row, _, view = self.cases[1][4]
        self.assertLess(view.first, view.owner)
        self.assertGreater(view.verified, view.shutdown)
        self.assertGreater(next(b for _, a, b in row["closes"] if a == view.closing), view.received)

    def test_native_marks(self):
        source, _, view = self.cases[0][3]
        waiter = source["trace"]["waiter"]
        rows = [list(map(int, mark.split())) for mark in source["marks"]]
        i, = [i for i, mark in enumerate(rows) if mark[0] == waiter["port"]]
        j, = [j for j, mark in enumerate(rows) if mark[9] == rows[i][3] and mark[11] == 40]
        # Source port, last drain read, watch, previous lifetime, vacancy,
        # socket-lock clock, dispatch. A one-ns inversion can fit in one tick.
        self.assertEqual((rows[i][6] + 1 - view.start) // 10**6, (view.freed - view.start) // 10**6)
        unused, = [port for c in source["trace"]["clients"] for _, port in c.get("reconnected", [])]
        edits = [(i, 0, unused, "client ports"), (i, 0, 0, "port"), (i, 0, rows[j][0], "port"),
                 (i, 1, 0, "EOF"), (i, 1, view.freed + 1, "EOF"),
                 (i, 2, 1 - rows[i][2], "predecessor"), (i, 3, 0, "predecessor"),
                 (i, 5, rows[i][6] + 1, "order"),
                 (j, 7, rows[j][7] + 1, "lifetime"),
                 (j, 13, view.owner - 1, "port exchange")]
        for index, column, value, reason in edits:
            with self.subTest(index=index, column=column, value=value):
                marks = deepcopy(rows)
                marks[index][column] = value
                row = dict(source, marks=[" ".join(map(str, mark)) for mark in marks])
                with self.assertRaisesRegex(ValueError, reason):
                    seat.associate(row)

    def test_traces(self):
        for name, reverse in (("seat", False), ("seat-reverse", True)):
            with TemporaryDirectory() as tmp, redirect_stdout(StringIO()):
                trace = Path(tmp, "record.trace")
                code = seat.replay(seat.HERE / (name + ".jsonl.gz"), reverse, trace)
                self.assertEqual(code, 1)
                self.assertEqual(trace.read_bytes(), (seat.HERE / (name + ".trace")).read_bytes())

    def test_judge(self):
        tool = os.environ.get("VIGIL", seat.MODEL.parents[2] / "vigil/bin/vigil")

        def judge(text):
            with TemporaryDirectory() as tmp:
                file = Path(tmp, "test.trace")
                file.write_text(text)
                return subprocess.run([tool, "judge", seat.MODEL, file, "--unit", "ms"],
                                      capture_output=True, text=True, timeout=30)

        for name in ("seat", "seat-reverse"):
            result = judge((seat.HERE / (name + ".trace")).read_text())
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual(result.stdout.count("violates admission (as recorded)"), 2)
            self.assertEqual(result.stdout.count("every property holds"), 1)
        _, _, view = self.cases[0][3]
        text = view.marks("control", True)
        for old, new, reason in (("assigned(5)", "assigned(6)", "same_seat"),
                                 ("verified(1) 989", "verified(1) 1000", "admission")):
            result = judge(text.replace(old, new))
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(reason, result.stdout + result.stderr)
