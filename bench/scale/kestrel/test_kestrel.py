import subprocess
import unittest

from .build import BOUNDARY, application
from .replay import HERE, checked, comparisons, read


class Comparison(unittest.TestCase):
    def setUp(self):
        self.rows = read(HERE / "trials.jsonl")

    def test_controls(self):
        code = (BOUNDARY / "kestrel/Program.cs").read_text()
        self.assertIn("SHA256.HashData(data)", code)
        plain = application(code, "plain")
        terminal = application(code, "terminal")
        self.assertIn("Results.Bytes(data)", plain)
        self.assertIn("BodyWriter.WriteAsync", terminal)
        self.assertNotIn("app.Map", terminal)
        for variant in (plain, terminal):
            self.assertNotIn("SHA256.HashData(data)", variant)
            self.assertTrue(variant.startswith(code.split("app.MapGet")[0]))
        with self.assertRaises(ValueError):
            application(plain, "plain")

    def test_all_ratios(self):
        items = list(comparisons(checked(self.rows)))
        self.assertEqual(len(items), 54)
        args = [f"{ratio.numerator}/{ratio.denominator}" for ratio in (item[4] for item in items)]
        proc = subprocess.run(["lean", "-DwarningAsError=true", "--run",
                               HERE.parent / "targets/Ratio.lean", *args],
                              stdout=subprocess.PIPE, text=True, check=True, timeout=90)
        self.assertEqual(proc.stdout.splitlines(), [x[5] for x in items])

    def test_missing(self):
        with self.assertRaises(ValueError):
            checked(self.rows[:-1])

    def test_duplicate(self):
        self.rows[4] = self.rows[1]
        with self.assertRaisesRegex(ValueError, "rotation"):
            checked(self.rows)

    def test_spurious_validator(self):
        self.rows[2]["headers"].append(["ETag", '"other"'])
        with self.assertRaisesRegex(ValueError, "probe"):
            checked(self.rows)

    def test_probe_framing(self):
        self.rows[0]["headers"].append(["Content-Length", "3"])
        with self.assertRaisesRegex(ValueError, "probe"):
            checked(self.rows)

    def test_portable(self):
        self.rows[5]["watch"] = 2
        with self.assertRaisesRegex(ValueError, "selection"):
            checked(self.rows)

    def test_repeat_binary(self):
        self.rows[4]["hashes"]["Http11.dll"] = "a" * 64
        with self.assertRaisesRegex(ValueError, "binary"):
            checked(self.rows)

    def test_process_time(self):
        self.rows[1]["client"]["cpu_ns"] += 1
        with self.assertRaisesRegex(ValueError, "process clock"):
            checked(self.rows)

    def test_count(self):
        self.rows[0]["requests"] -= 1
        with self.assertRaisesRegex(ValueError, "workload"):
            checked(self.rows)

    def test_limits(self):
        # A consistent edit to the measured wall time cannot be detected.
        self.rows[0]["wall_ns"] *= 2
        checked(self.rows)
