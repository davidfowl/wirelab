import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from replay import ARMS, CASES, SAVED, compare, read, savings, validate


class Evidence(unittest.TestCase):
    def setUp(self):
        with (Path(__file__).parent / "results/runs.jsonl").open() as source:
            self.rows = list(map(json.loads, source))

    def test_saved(self):
        self.assertEqual(len(validate(self.rows)), 32)

    def test_reversed_saving(self):
        data = validate(self.rows)
        pairs = [(data[i, "stock"]["absolute"], data[i, "slice"]["absolute"]) for i in range(1, 9)]
        self.assertEqual(savings(pairs), [64] * 8)
        a, b = pairs[0]
        a["bytes"], b["bytes"] = b["bytes"], a["bytes"]
        self.assertEqual(savings(pairs), [-64] + [64] * 7)

    def test_schedule(self):
        for rows in (self.rows[:-1], self.rows + self.rows[:1], self.rows[::-1]):
            with self.assertRaises(ValueError):
                validate(rows)

    def test_build_swap(self):
        for field in ("driver", "library"):
            with self.subTest(field=field), self.assertRaises(ValueError):
                validate([dict(self.rows[0], **{field: "a" * 64})] + self.rows[1:])
        for row in self.rows:
            row["library"] = self.rows[0]["library"]
        with self.assertRaises(ValueError):
            validate(self.rows)

    def test_samples(self):
        samples = self.rows[0]["samples"]
        for field, bad in (("count", 8192), ("cpuTicks", True), ("elapsedTicks", -1),
                           ("name", "links"), ("bytes", 0), ("peakBytes", 1)):
            old = samples[1][field]
            samples[1][field] = bad
            with self.subTest(field=field), self.assertRaises(ValueError):
                validate(self.rows)
            samples[1][field] = old

    def test_retained_results(self):
        flags = []
        for run in SAVED:
            data = read(Path(__file__).parent / run)
            for left, right in (ARMS[:2], ARMS[2:]):
                for case in CASES:
                    pairs = [(data[i, left][case], data[i, right][case]) for i in range(1, 9)]
                    expected = 64 if (right, case) == ("slice", "absolute") else 0
                    self.assertEqual(savings(pairs), [expected] * 8, (run, right, case))
                    _, _, slower, investigate = compare(pairs)
                    if investigate:
                        flags.append((run, right, case, slower))
        # This checks the historical verdict. The long-target slowdown is open.
        self.assertEqual(flags, [("repeat", "slice", "long-target", 7)])

    def test_wrong_execution_settings(self):
        info = json.loads((Path(__file__).parent / "results/host.json").read_text())
        with TemporaryDirectory() as folder:
            for field, value in (("cpu", -1), ("processors", 1), ("tiering", 1),
                                 ("sdk", "10.0.100"), ("runtime", [])):
                with self.subTest(field=field), self.assertRaisesRegex(ValueError, "host settings"):
                    (Path(folder) / "host.json").write_text(json.dumps(info | {field: value}))
                    read(Path(folder))

    def test_threshold(self):
        def flagged(cpu, elapsed, n):
            a = dict(cpuTicks=100, elapsedTicks=100)
            b = dict(cpuTicks=cpu, elapsedTicks=elapsed)
            return compare([(a, b)] * n + [(a, a)] * (8 - n))[-1]
        self.assertTrue(flagged(106, 106, 7))
        self.assertFalse(flagged(106, 106, 6))
        self.assertFalse(flagged(105, 106, 8))
        self.assertFalse(flagged(106, 105, 8))


if __name__ == "__main__":
    unittest.main()
