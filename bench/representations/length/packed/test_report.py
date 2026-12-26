import csv
from pathlib import Path
import tempfile
import unittest

from .report import samples
from .run import METHODS, candidate, source

HERE = Path(__file__).resolve().parent


class PackedTests(unittest.TestCase):
    def test_both_directions_and_rebuild(self):
        for root in (HERE, HERE / "repeat"):
            data = samples(root)
            for mode in METHODS:
                self.assertEqual(len(data["mix", mode]), 12)
        self.assertEqual((HERE / "sizes.csv").read_text(), (HERE / "repeat/sizes.csv").read_text())

    def test_missing_or_corrupt_recording(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with (HERE / "forward.csv").open() as f:
                rows = list(csv.reader(f))
            for key, value in (("mode", "changed"), ("checksum", "-1"), ("iterations", "0"),
                               ("allocated_bytes", "1"), ("process_ns_0", "nan")):
                altered = rows[1].copy()
                altered[rows[0].index(key)] = value
                with (root / "forward.csv").open("w") as f:
                    csv.writer(f).writerows([rows[0], altered, *rows[2:]])
                with self.subTest(key=key), self.assertRaises(ValueError):
                    samples(root)

    def test_shared_long_path(self):
        shipping = source()
        for name in ("Pairs", "Packed", "Framework"):
            self.assertTrue(candidate(name).endswith(shipping[shipping.index("    [MethodImpl"):]))

    def test_server_recordings(self):
        from contextlib import redirect_stdout
        from io import StringIO
        from .socket_report import check
        with redirect_stdout(StringIO()):
            check(HERE)
            check(HERE / "runtime")
        with (HERE / "serial.csv").open() as a, (HERE / "runtime/serial.csv").open() as b:
            keys = ("case", "pair", "build", "n", "signature")
            self.assertEqual([tuple(r[k] for k in keys) for r in csv.DictReader(a)],
                             [tuple(r[k] for k in keys) for r in csv.DictReader(b)])

    def test_session_and_length_codegen(self):
        for directory, session in ((HERE, "Session.MoveNext"), (HERE / "runtime", "Session")):
            with (directory / "codegen.csv").open() as source_file:
                rows = list(csv.DictReader(source_file))
            sizes = {(r["build"], r["method"]): int(r["bytes"]) for r in rows}
            self.assertEqual(len(rows), len(sizes))
            for method in (session, "Field", "Count[byte]", "LongOrEmptyLength[byte]"):
                self.assertEqual(sizes["before", method], sizes["after", method])
            self.assertTrue(all(r["tier"] == "FullOpts" and int(r["bytes"]) > 0 for r in rows))
            for method in ("Packed", "Count"):
                self.assertIn(("after", method), sizes)
                self.assertNotIn(("before", method), sizes)
