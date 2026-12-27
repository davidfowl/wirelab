from contextlib import redirect_stdout
from copy import deepcopy
import io
from pathlib import Path
import subprocess
import unittest

from ..replay import evaluate
from .replay import ARCHIVES, corroborated, decide, inspect, load


class Accounting(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.series = list(map(load, ARCHIVES))

    def test_both_archives_required(self):
        with self.assertRaises(ValueError):
            decide(self.series[:1])
        with redirect_stdout(io.StringIO()), self.assertRaisesRegex(ValueError, "repeated process"):
            decide([self.series[0]] * 2)

    def test_mixed_builds(self):
        rows = deepcopy(self.series[1])
        for row in rows:
            row["hashes"]["jit/Cold"] = "f" * 64
        with redirect_stdout(io.StringIO()), self.assertRaisesRegex(ValueError, "different build"):
            decide([self.series[0], rows])

    def test_barriers(self):
        for key, value, error in [
            ("identity", [1, 2], "different process"), ("VmHWM", 1, "invalid status"),
            ("Pss", 0, "invalid rollup"), ("Rss", True, "invalid rollup"),
            ("stamp", 1, "barrier order"), ("rollup", 10**15, "queue overlaps"),
        ]:
            with self.subTest(key=key):
                rows = self.series[0].copy()
                rows[0] = deepcopy(rows[0])
                rows[0]["windows"][0]["after"][key] = value
                with self.assertRaisesRegex(ValueError, error):
                    inspect(rows, set())

    def test_unexplained_drop_vetoes_startup(self):
        rows = self.series[0].copy()
        rows[0] = deepcopy(rows[0])
        # A peak above both Linux samples cannot be corroborated.
        rows[0]["batches"][0]["peak"] = 2**40
        with redirect_stdout(io.StringIO()):
            self.assertFalse(decide([rows, self.series[1]]))

    def test_corroborated_drop_preserves_strict_failure(self):
        rows = self.series[0].copy()
        rows[0] = deepcopy(rows[0])
        for peak, batch, window in zip((2**31, 2**30), rows[0]["batches"], rows[0]["windows"], strict=True):
            batch["peak"] = peak
            window["before"]["VmHWM"] = peak
            window["after"]["VmHWM"] = peak
        output = io.StringIO()
        with redirect_stdout(output):
            self.assertTrue(decide([rows, self.series[1]]))
        self.assertIn("strict peak REJECT", output.getvalue())
        # The two ranges now touch at exactly one endpoint.
        rows[0]["windows"][1]["after"]["VmHWM"] = 2**31
        with redirect_stdout(io.StringIO()):
            self.assertFalse(decide([rows, self.series[1]]))

    def test_constant_clock_offset(self):
        # Add one unknown offset to the server clock. The two handshakes
        # bound that offset from below. That endpoint maximizes reply delay.
        for rows, expected in zip(self.series, [(97950, 253), (94719, 263)], strict=True):
            cells = {}
            corrections = []
            for row in rows:
                correction = min(w["begin"] - w["before"]["stamp"] for w in row["windows"])
                corrections.append(correction)

                def clocks(t):
                    return t["reply"] - t["start"] + correction, t["last"] - t["start"]

                for b in row["batches"]:
                    key = row["point"][1], row["first"], row["observer"], b["queued"]
                    pairs, warm = cells.setdefault(key, ([], []))
                    pairs.extend(map(clocks, b["measured"]))
                    warm.extend(max(clocks(t)) for t in b["warmups"])
            results = [evaluate(*cell) for cell in cells.values()]
            self.assertEqual(len(results), 16)
            self.assertTrue(all(r[0] for r in results))
            self.assertEqual((max(corrections), min(r[1] for r in results)), expected)

    def test_brackets(self):
        cases = []
        for series in self.series:
            for row in series:
                old, new = (b["peak"] for b in row["batches"])
                values = [w[side]["VmHWM"] for w in row["windows"] for side in ("before", "after")]
                cases.append((old, new, *values))
        # Reversed, touching, overlapping, out of bounds and exact singleton intervals.
        cases.extend([(7, 5, 8, 7, 5, 4), (7, 5, 6, 7, 5, 6), (7, 5, 5, 7, 5, 7),
                      (7, 5, 8, 9, 4, 5), (7, 5, 7, 7, 5, 5)])
        expected = [str(corroborated(a, b, sorted((x, y)), sorted((z, t)))).lower()
                    for a, b, x, y, z, t in cases]
        self.assertEqual(expected[-5:], ["true", "false", "false", "false", "true"])
        actual = subprocess.check_output(
            ["lean", "-DwarningAsError=true", "--run", Path(__file__).with_name("Bracket.lean")],
            input="".join(" ".join(map(str, case)) + "\n" for case in cases), text=True, timeout=90)
        self.assertEqual(actual.splitlines(), expected)
