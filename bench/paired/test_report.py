import contextlib
import io
from pathlib import Path
import tempfile
import unittest

from bench.paired.report import report
from bench.paired.run import BINARY, LANES, SIZES, targets


def samples():
    for lanes in LANES:
        for size in SIZES:
            for trial, order in enumerate((("C#", "Kestrel"), ("Kestrel", "C#")), 1):
                for engine in order:
                    yield dict(lanes=lanes, body_bytes=size, trial=trial, server=engine,
                               warmup=256, requests=512, cpu_ns=512000*(1 if engine == "C#" else 2),
                               allocated_bytes=512*(1000 if engine == "C#" else 300),
                               wall_ns=2000000, peak_kib=1024, p50_ns=2000, p99_ns=5000)


class PairedResults(unittest.TestCase):
    def test_targets(self):
        self.assertEqual(targets(None, None), (("C#", "C#", BINARY), ("Kestrel", "Kestrel", BINARY)))
        with tempfile.TemporaryDirectory() as work:
            before, after = (Path(work)/name/"Paired.dll" for name in ("old", "new"))
            for binary in (before, after):
                binary.parent.mkdir()
                binary.touch()
            for paths in ((before, None), (None, after), (before, before), (before, after)):
                with self.assertRaises(ValueError):
                    targets(*paths)
            for binary in (before, after):
                binary.with_name("Http11.dll").touch()
            for suffix in (".dll", ".runtimeconfig.json", ".deps.json"):
                before.with_suffix(suffix).touch()
                after.with_suffix(suffix).touch()
            for suffix in (".dll", ".runtimeconfig.json", ".deps.json"):
                with self.subTest(suffix=suffix):
                    file = after.with_suffix(suffix)
                    file.write_bytes(b"changed")
                    with self.assertRaises(ValueError):
                        targets(before, after)
                    file.unlink()
                    with self.assertRaises(ValueError):
                        targets(before, after)
                    file.touch()
            self.assertEqual(targets(before, after), (("before", "C#", before), ("after", "C#", after)))

    def test_revisions(self):
        rows = [dict(row, server="before" if row["server"] == "C#" else "after") for row in samples()]
        with contextlib.redirect_stdout(io.StringIO()) as output:
            report(rows)
        self.assertIn("after minus before", output.getvalue())
        self.assertIn("| 1 | 3 | +1.00 | 0/2 | 2/2 |", output.getvalue())
        for bad in ([rows[1], rows[0], *rows[2:]], rows[:2] + list(samples())[2:]):
            with self.assertRaises(ValueError):
                report(bad)

    def test_units_and_pairs(self):
        with contextlib.redirect_stdout(io.StringIO()) as output:
            report(samples())
        self.assertIn("| 4 | 65,536 | C# | 1.00 [1.00–1.00] | 1,000.0 | 1.00 | 256,000 | 2.0 | 5.0 |",
                      output.getvalue())
        self.assertIn("| 1 | 3 | -1.00 | 2/2 | 0/2 |", output.getvalue())

    def test_incomplete_or_inconsistent(self):
        rows = list(samples())
        for bad in ([], rows[1:], rows[4:], rows + rows, [rows[1], rows[0], *rows[2:]],
                    [dict(rows[0], server="other"), *rows[1:]],
                    [dict(rows[0], allocated_bytes=0), *rows[1:]],
                    [dict(rows[0], requests=256), *rows[1:]],
                    [dict(rows[0], p99_ns=1), *rows[1:]]):
            with self.subTest(size=len(bad)), self.assertRaises(ValueError):
                report(bad)


if __name__ == "__main__":
    unittest.main()
