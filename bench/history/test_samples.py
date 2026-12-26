"""Exercise real captures and reject one changed observation at a time."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from .samples import read


BENCH = Path(__file__).resolve().parents[1]
SERVERS = ["Kestrel", "Go", "Node", "nginx", "C#", "Blood", "Rattle"]


class Samples(unittest.TestCase):
    def test_history(self):
        for name, servers, lanes, trials, warmup in (
            ("library.csv", SERVERS, 1, 5, 2048),
            ("csharp/fields/engines.csv", SERVERS, 1, 5, 2048),
            ("warm.csv", SERVERS[-3:], 1, 3, 16384),
            ("servers/engines.csv", SERVERS, 1, 7, 2048),
            ("servers/four.csv", SERVERS, 4, 7, 2048),
        ):
            with self.subTest(name=name):
                data = read(BENCH / name, servers, lanes, trials, warmup, 8192)
                self.assertEqual(list(data), servers)
                for rows in data.values():
                    self.assertEqual([r["trial"] for r in rows], list(range(1, trials + 1)))
                    for row in rows:
                        self.assertNotIn("server", row)
                        self.assertEqual(row["lanes"], lanes)
                        self.assertIsInstance(row["cpu_ns"], int)
                        self.assertIsInstance(row["p99_us"], float)

    def test_dimensions(self):
        path = BENCH / "library.csv"
        for args in (
            ([], 1, 5, 2048, 8192),
            (SERVERS + ["Go"], 1, 5, 2048, 8192),
            (SERVERS, 4, 5, 2048, 8192),
            (SERVERS, 1, 4, 2048, 8192),
            (SERVERS, 1, 6, 2048, 8192),
            (SERVERS, 1, 5, 1024, 8192),
            (SERVERS, 1, 5, 2048, 4096),
        ):
            with self.subTest(args=args), self.assertRaises(ValueError):
                read(path, *args)

    def test_altered_capture(self):
        header, a, b, *rest = (BENCH / "servers/four.csv").read_text().splitlines()
        with TemporaryDirectory() as folder:
            path = Path(folder) / "trial.csv"

            def reject(lines):
                path.write_text("\n".join(lines) + "\n")
                with self.assertRaises(ValueError):
                    read(path, SERVERS, 4, 7, 2048, 8192)

            for lines in (
                [], [header], [header, a, b, *rest[:-1]], [header, a, b, *rest, a],
                [header, b, a, *rest], [header, a, a, *rest],
                [header.replace("lanes", "trial"), a, b, *rest],
                [header + ",body_bytes", a, b, *rest],
                [header, a + ",", b, *rest], [header, a.rsplit(",", 1)[0], b, *rest],
            ):
                with self.subTest(first=lines[:2]):
                    reject(lines)

            values = dict(zip(header.split(","), a.split(",")))
            impossible = dict(values, p50_us="1000000", p99_us="1000000")
            with self.assertRaisesRegex(ValueError, "more time"):
                read_output = ",".join(impossible.values())
                path.write_text("\n".join((header, read_output, b, *rest)))
                read(path, SERVERS, 4, 7, 2048, 8192)

            for column, bad in (
                ("trial", "2"), ("lanes", "1"), ("server", "other"),
                ("wall_ns", "0"), ("cpu_ns", "-1"), ("requests", "8192.0"),
                ("p50_us", "nan"), ("p99_us", "inf"), ("p50_us", "0"),
                ("p99_us", "0.001"), ("p99_us", values["wall_ns"]),
                ("cpu_us_per_request", str(float(values["cpu_us_per_request"]) + 0.001)),
                ("cpu_pct_one_core", str(float(values["cpu_pct_one_core"]) - 0.01)),
                ("rps", str(int(values["rps"]) + 1)),
                ("peak_kib", str(int(values["peak_kib"]) + 1)),
                ("hwm_kib", str(int(values["peak_kib"]) + 1)),
            ):
                with self.subTest(column=column, bad=bad):
                    altered = ",".join((values | {column: bad}).values())
                    reject([header, altered, b, *rest])
