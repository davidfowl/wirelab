import contextlib
import io
import unittest

from bench.paired.report import report
from bench.paired.run import LANES, SIZES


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
