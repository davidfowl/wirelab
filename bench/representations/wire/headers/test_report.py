from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from . import inline, socket_run
from .alternate import alternate, CASES, ORDERS
from .build import trial, original

HERE = Path(__file__).resolve().parent


class FieldLoopTests(unittest.TestCase):
    def test_measurements(self):
        with redirect_stdout(StringIO()):
            inline.report(HERE / "inline.csv")
            alternate.report(HERE / "alternate.csv", CASES, ORDERS)
            socket_run.report(HERE / "serial.csv", 16)

    def test_corrupt_rows(self):
        with TemporaryDirectory() as tmp, redirect_stdout(StringIO()):
            path = Path(tmp) / "samples.csv"
            for name, read in (("inline", inline.report), ("serial", lambda p: socket_run.report(p, 16)),
                               ("alternate", lambda p: alternate.report(p, CASES, ORDERS))):
                text = (HERE / (name + ".csv")).read_text().splitlines(keepends=True)
                for rows in (text[:-1], text + text[-1:], [text[0], text[2], text[1], *text[3:]]):
                    path.write_text("".join(rows))
                    with self.assertRaises((AssertionError, ValueError)):
                        read(path)

    def test_one_change_per_build(self):
        source = original()
        self.assertEqual(source, trial(source, "before"))
        for choice in ("buffered", "literal", "folded"):
            result = trial(source, choice)
            self.assertNotEqual(result, source)
            if choice == "buffered":
                self.assertIn("await ReadMore(Limits.LineBytes, stop)", result)
                self.assertIn("RequestLine(false, stop)", result)
            else:
                self.assertEqual(result[result.index("    async Task Session("):],
                                 source[source.index("    async Task Session("):])
