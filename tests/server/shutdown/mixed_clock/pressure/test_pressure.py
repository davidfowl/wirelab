"""Require the actual write, scheduled CPU, compiler overlap and FIFO order."""
from itertools import product
import subprocess
import unittest

from .capture import schedule
from .replay import HERE, brackets, report, series, verify_order


class Pressure(unittest.TestCase):
    def test_placement_balance(self):
        expected = sorted((client, server, traced) for client, server in [(0, 0), (0, 1), (1, 0)]
                          for traced in (False, True))
        for reverse in (False, True):
            for stage in ("before", "during", "after"):
                rows = [row[1:] for row in schedule(reverse) if row[0] == stage]
                self.assertEqual(sorted(rows), expected)

    def test_reject_wrong_mask(self):
        data = report.records(HERE / "one.jsonl")
        data[0]["masks"]["server"] = [data[0]["cpus"][1]]
        with self.assertRaisesRegex(ValueError, "placement"):
            series(data, False)

    def test_reject_wrong_direction(self):
        data = report.records(HERE / "two.jsonl")
        with self.assertRaisesRegex(ValueError, "direction"):
            series(data, False)

    def test_missed_tick_is_a_miss(self):
        data = report.records(HERE / "one.jsonl")
        read = data[6]["portable"]["2"]
        read["after"]["blood"] = read["before"]["blood"]
        self.assertIn((7, "no blood tick for 2"), series(data, False))

    def test_reject_reversed_prints(self):
        row = report.records(HERE / "controls.jsonl")[0]
        # Both calls are individually plausible but 3 cannot precede 1.
        self.assertEqual(row["lines"][1][0], "interrupted 3")
        row["writers"][0].update(printing=1, printed=2)
        with self.assertRaisesRegex(ValueError, "FIFO"):
            list(brackets(row))

    def test_opposite_outcomes(self):
        rows = report.records(HERE / "controls.jsonl")
        self.assertEqual([r["reports"]["2"]["line"] for r in rows], ["interrupted 3"] * 2)
        self.assertEqual([r["decision"]["passed"] for r in rows], [0, 1])
        self.assertEqual(verify_order(rows)[0], 6)

    def test_order_against_publication_points(self):
        args, expected = [], []
        for a, b, c, d in product(range(4), repeat=4):
            orders = [x <= y for x in range(a, b + 1) for y in range(c, d + 1)]
            if any(orders):
                args.append(f"{a},{b},{c},{d}")
                # Equal clock readings permit either FIFO order.
                reverse = any(y <= x for x in range(a, b + 1) for y in range(c, d + 1))
                expected.append("ambiguous" if reverse else "forced")
        command = ["lean", "-DwarningAsError=true", "--run", HERE / "First.lean"]
        self.assertEqual(subprocess.check_output(command + args, text=True).splitlines(), expected)
        for broken in ("7,8,3,4", "2,1,3,4", "1,2,4,3"):
            result = subprocess.run(command + [broken], capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("inconsistent FIFO", result.stderr + result.stdout)
