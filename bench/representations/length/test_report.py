import csv
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from . import padded
from .report import timing


class LengthTests(unittest.TestCase):
    def test_recorded_native_capacities(self):
        from .native.capacity import cases
        path = Path(__file__).parent / "native/8cca392c/capacity.csv"
        with path.open() as source:
            reader = csv.reader(source)
            self.assertEqual(next(reader), ["case", "width", "build", "option_bytes",
                                            "digit_capacity", "selected_capacity"])
            for name, _, _, digits, selected in cases():
                for width in ("8192", "64", "1"):
                    field = str(max(8, selected) if selected else 0)
                    self.assertEqual(next(reader), [name, width, "before", "24", "8" if digits else "0", field])
                    self.assertEqual(next(reader), [name, width, "after", "16", "0", field])
            self.assertIsNone(next(reader, None))

    def test_interleaved_spelling_and_routes(self):
        from .native import control
        run = padded.run
        with patch.dict(run.CASES), patch.dict(run.FIXED_PATHS), patch.object(control.control, "CASES_TO_TIME"):
            control.configure()
            control.control.fields()
            self.assertEqual(run.FIXED_PATHS["padded"], b"/echo")
            self.assertEqual(run.FIXED_PATHS["fixed"], b"/echo")
            self.assertIn(b"Content-Length: 3\r\n", run.CASES["fixed"])
            expected = run.CASES["fixed"].replace(b": 3\r\n", b": " + b"0" * 1023 + b"3\r\n")
            self.assertEqual(run.CASES["padded"], expected)
            self.assertEqual(control.control.CASES_TO_TIME, ("fixed", "padded", "echo", "mixed"))

    def test_padded_fixed(self):
        with patch.dict(padded.run.CASES):
            padded.workload()
            original = padded.run.CASES["fixed"]
            padded.padded()
            expected = original.replace(b": 3\r\n", b": " + b"0" * 1023 + b"3\r\n")
            self.assertEqual(padded.run.CASES["fixed"], expected)
            with patch.object(padded, "workload"), self.assertRaises(ValueError):
                padded.padded()

    def test_require_schedule_and_valid_metrics(self):
        root = Path(__file__).parent
        lines = (root / "padded/rust.csv").read_text().splitlines(keepends=True)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "input.csv"
            with self.assertRaises(AssertionError):
                timing(root / "padded/rust.csv", "rust", ["fixed"], 4096, {("rust", "fixed"): "changed"})
            for invalid in (lines[:-1], [lines[0], lines[2], lines[1], *lines[3:]]):
                path.write_text("".join(invalid))
                with self.assertRaises(AssertionError):
                    timing(path, "rust", ["fixed"], 4096, {})
            for index, value in [(4, "64"), (5, "nan"), (7, "0"), (9, "999999"), (11, "")]:
                row = lines[1].strip().split(",")
                row[index] = value
                path.write_text(lines[0] + ",".join(row) + "\n" + "".join(lines[2:]))
                with self.subTest(index=index), self.assertRaises(AssertionError):
                    timing(path, "rust", ["fixed"], 4096, {})
