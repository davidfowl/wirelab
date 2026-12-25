import json
import unittest
from copy import deepcopy

import bdn
from compare import HERE, compare, validate


class Evidence(unittest.TestCase):
    def test_threshold(self):
        def sample(cpu, elapsed):
            return [dict(cpuTicks=cpu, elapsedTicks=elapsed)]

        stock = [sample(100, 100)] * 8
        slow = [sample(106, 106)] * 7
        self.assertTrue(compare(stock, slow + [sample(40, 40)])[3])
        self.assertFalse(compare(stock, [sample(105, 110)] * 8)[3])
        # Seven CPU increases and seven elapsed increases can have only six in common.
        result = compare(stock, slow[:6] + [sample(110, 90), sample(90, 110)])
        self.assertEqual(result[2:], (6, False))

    def test_later_windows_are_one_block(self):
        original = [dict(cpuTicks=n, elapsedTicks=n) for n in (10, 10, 80)]
        variant = [dict(cpuTicks=n, elapsedTicks=n) for n in (20, 20, 40)]
        cpu, elapsed, slower, _ = compare([original] * 8, [variant] * 8)
        self.assertAlmostEqual(cpu, -20)
        self.assertAlmostEqual(elapsed, -20)
        self.assertEqual(slower, 0)

    def test_saved_windows(self):
        folder = HERE / "results"
        builds = json.loads((folder / "builds.json").read_text())
        with (folder / "windows.jsonl").open() as f:
            rows = list(map(json.loads, f))
        validate(rows, builds)
        altered = deepcopy(rows)
        altered[2]["library"] = builds["utf8"]["Http11.dll"]
        with self.assertRaisesRegex(ValueError, "assembly"):
            validate(altered, builds)
        with self.assertRaises(ValueError):
            validate(rows[:-1], builds)
        with self.assertRaisesRegex(ValueError, "order"):
            validate([rows[1], rows[0], *rows[2:]], builds)
        rows[0]["handler"].pop()
        with self.assertRaisesRegex(ValueError, "window"):
            validate(rows, builds)

    def test_untrimmed(self):
        rows = json.loads((HERE / "results/bdn.json").read_text())
        bdn.validate(rows)
        final = rows[-1]["measurements"].pop()
        with self.assertRaises(ValueError):
            bdn.validate(rows)
        rows[-1]["measurements"].append(dict(final, IterationStage="Result"))
        with self.assertRaises(ValueError):
            bdn.validate(rows)
