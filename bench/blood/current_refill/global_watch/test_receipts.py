"""Exercise both the recorded miss and synthetic successor records."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import unittest

from . import receipts


class Receipts(unittest.TestCase):
    def setUp(self):
        self.row = json.loads(Path(__file__).with_name("receipts.json").read_text())

    def check(self, marks):
        with redirect_stdout(StringIO()) as log:
            result = receipts.replay(dict(self.row, marks=marks))
        return result, log.getvalue()

    def test_record(self):
        result, log = self.check(self.row["marks"][::-1])
        self.assertEqual(result, 1)
        self.assertIn("('successor', 'absent'), 2", log)
        self.assertIn("('direct', 'refused'), 1", log)
        self.assertIn("visits 2 from successor hints 0 peak 1", log)

    def test_chain(self):
        start = self.row["window"][0]
        lines = ["send 3 7 4 0 4 1", "pop 3 7 4 3 1 16", "send 3 7 3 4 2 1",
                 "pop 3 7 3 0 1 0", f"visit 7 3 0 3 15 4 2 0 {start} {start + 1}"]
        self.assertEqual(self.check(lines)[0], 0)
        for index, old, new, error in (
            (0, "7", "8", "missing mark"), (2, "2 1", "2 0", "refused"),
            (1, "16", "15", "successor mismatch"), (3, "0 1 0", "1 1 0", "recipient"),
            (3, "0 1 0", "0 0 0", "empty pop"), (4, "2 0 ", "2 1 ", "visit gap"),
            (4, "4 2", "4 1", "visit identity"),
        ):
            broken = lines.copy()
            broken[index] = broken[index].replace(old, new)
            with self.assertRaisesRegex(ValueError, error):
                self.check(broken)
        for i, kind in ((0, "send"), (1, "pop"), (4, "visit")):
            with self.assertRaisesRegex(ValueError, "duplicate " + kind):
                self.check(lines + [lines[i]])

    def test_limits(self):
        lines = ["send 0 1 4 0 1 1"]
        self.assertIn("unobserved", self.check(lines)[1])
        self.assertIn("empty", self.check(lines + ["pop 0 1 4 0 0 0"])[1])
        self.assertIn("unfinished", self.check(lines + ["pop 0 1 4 0 1 0"])[1])
        # No marks at all cannot establish a successor visit.
        self.assertEqual(self.check([])[0], 1)
