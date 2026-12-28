"""Compare Lean's endpoint decision with every offset on a small signed grid."""
from itertools import combinations_with_replacement, product
from pathlib import Path
import subprocess
from unittest import TestCase


def lean(rows):
    text = "".join(" ".join(map(str, row)) + "\n" for row in rows)
    return subprocess.run(["lean", "-DwarningAsError=true", "--run", Path(__file__).with_name("Offset.lean")],
                          input=text, text=True, capture_output=True, timeout=60)


class Offset(TestCase):
    def test_all_offsets_and_shifted_origins(self):
        grid = range(-2, 3)
        rows, expected = [], []
        for (low, high), deadline, marks in product(combinations_with_replacement(grid, 2), grid,
                                                     combinations_with_replacement(grid, 4)):
            stages = {sum(t <= deadline + x for t in marks) for x in range(low, high + 1)}
            answer = min(stages) if len(stages) == 1 else 5
            for client, server in ((0, 0), (17, -11)):
                shift = server - client
                rows.append((low + shift, high + shift, deadline + client, *(t + server for t in marks)))
                expected.append(answer)
        self.assertEqual(len(rows), 2 * 5250)
        self.assertEqual(set(expected), set(range(6)))
        result = lean(rows)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(), list(map(str, expected)))

    def test_write_returns_after_client_checked(self):
        start, checked = 3, 9
        first, dispatch, write, resumed = 5, 6, 8, 13
        low, high = write - checked, first - start
        self.assertGreater(resumed - checked, high)  # Using return would exclude every offset.
        result = lean([(low, high, checked, first, dispatch, write, resumed)])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(), ["3"])

    def test_invalid_inputs(self):
        for row, error in (((1, 0, 1, 0, 0, 0, 0), "invalid clock bounds"),
                           ((0, 0, 1, 0, 0, 2, 1), "invalid clock bounds"),
                           ((0, 0, 1, 1, "bad", 2, 3), "expected low high")):
            with self.subTest(row=row):
                result = lean([row])
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(error, result.stderr)
                self.assertEqual(result.stdout, "")
