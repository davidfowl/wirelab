"""Preserve the counterexample where two wrong answers cancelled out."""
from collections import Counter
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from .measure import ORDER, compare, samples, verify_decisions


class ComparisonTest(unittest.TestCase):
    def test_swap_opposite_calls(self):
        path = Path(__file__).with_name("first.jsonl")
        groups = list(samples(map(json.loads, path.read_text().splitlines()), ORDER))
        totals = {}
        for queued, _, metric, counts in compare(groups):
            totals.setdefault((queued, metric), Counter()).update(counts)
        # The first two overlap blocks disagree on the first accept attempt.
        # Reordering just those calls keeps every aggregate count unchanged.
        import subprocess
        original = subprocess.check_output

        def permute(*args, **kwargs):
            lines = original(*args, **kwargs).splitlines()
            indices = [i for i, line in enumerate(lines) if line in ("lower", "higher", "unclear")]
            a, b = indices[0], indices[6]
            self.assertEqual({lines[a], lines[b]}, {"lower", "higher"})
            lines[a], lines[b] = lines[b], lines[a]
            return "\n".join(lines)

        with patch("subprocess.check_output", permute):
            with self.assertRaisesRegex(ValueError, "1 overlap block 0 attempt"):
                verify_decisions(groups, totals)
