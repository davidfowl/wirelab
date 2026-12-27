from contextlib import redirect_stdout
from io import StringIO
import tempfile
import unittest
from hashlib import sha256
from pathlib import Path

from .report import ALL, CURRENT, CASES_TO_TIME, HERE, changes, check_captures, read, reference, validate


class ReaderTests(unittest.TestCase):
    def test_reject_swapped_control_files(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            with (root / "captures.sha256").open("w") as manifest:
                for file in ("all.csv", "current.csv", "identical.csv", "interleaved.csv"):
                    (root / file).write_bytes(file.encode())
                    print(sha256(file.encode()).hexdigest(), file, sep="  ", file=manifest)
            check_captures(root)
            (root / "identical.csv").write_bytes(b"interleaved.csv")
            (root / "interleaved.csv").write_bytes(b"identical.csv")
            with self.assertRaisesRegex(ValueError, "capture digest"):
                check_captures(root)

    def test_native_repeat(self):
        repeat = HERE / "repeat"
        self.assertEqual((HERE / "driver.txt").read_bytes(), (repeat / "driver.txt").read_bytes())
        with redirect_stdout(StringIO()):
            validate(HERE)
            validate(repeat)

    def test_public_schedules(self):
        signatures = reference()
        self.assertEqual(set(ALL), set(signatures))
        for name, cases, n, control in (("", ALL, 4096, False), ("current", CURRENT, 8192, False),
                                        ("current/interleaved", CASES_TO_TIME, 4096, True),
                                        ("current/identical", CASES_TO_TIME, 4096, True)):
            rows = read(HERE.parent / name / "rust.csv", "rust", cases, n, control, signatures)
            self.assertEqual(len(changes(rows, "small", "cpu_ns")), 6)

    def test_reject_mixed_captures(self):
        lines = (HERE.parent / "rust.csv").read_text().splitlines(keepends=True)
        signatures = reference()
        with self.assertRaises(ValueError):
            read(HERE.parent / "rust.csv", "native", ALL, 4096, False, signatures)
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "samples.csv"
            for sample in (lines[:-1], lines + lines[-1:], [lines[0], lines[2], lines[1], *lines[3:]]):
                path.write_text("".join(sample))
                with self.assertRaises(ValueError):
                    read(path, "rust", ALL, 4096, False, signatures)
            for field, bad in ((0, "1"), (1, "native"), (2, "large"), (3, "after"), (4, "64"),
                               (5, "nan"), (6, "-1"), (7, "inf"), (8, "0"), (9, "99999999"),
                               (10, "0"), (11, ""), (11, "changed")):
                sample = lines[1].strip().split(",")
                sample[field] = bad
                path.write_text(lines[0] + ",".join(sample) + "\n" + "".join(lines[2:]))
                with self.subTest(field=field, bad=bad), self.assertRaises(ValueError):
                    read(path, "rust", ALL, 4096, False, signatures)
