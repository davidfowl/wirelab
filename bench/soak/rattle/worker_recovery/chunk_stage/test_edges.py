"""Offline controls for #257. Completion cannot identify the exact reserve time."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from . import edges

PINS = ("ab" * 32, "cd" * 32)


def synthetic():
    # Use the minimum capacity outside the two explicit reservations.
    for kind, n, cut, checksum in edges.cases():
        guard = max(8, n) if n else 0
        chunk = guard
        if kind and n >= 24576:
            chunk = 393216 if n < 327680 else 4194304
        yield kind, n, cut, checksum, guard, chunk


class EdgeTests(TestCase):
    def test_both_framings_and_cuts(self):
        cases = {(kind, n, cut) for kind, n, cut, _ in edges.cases()}
        self.assertEqual(len(cases), len(edges.cases()))
        for kind in (0, 1):
            for n, cut in ((0, 0), (1, 0), (300000, 16384), (4194304, 0)):
                self.assertIn((kind, n, cut), cases)
            for edge in (24576, 327680, 393216, 196608, 2097152):
                for delta in (-1, 0, 1):
                    self.assertIn((kind, edge + delta, edge // 2), cases)
                    self.assertIn((kind, 4194304, edge + delta), cases)

    def test_lost_reservation_or_one_byte_late(self):
        for n in (24576, 327680):
            row = next(r for r in synthetic() if r[:2] == (1, n))
            broken = [(*row[:-1], row[-2])]
            self.assertFalse(edges.violations(broken))
            with self.assertRaisesRegex(ValueError, "chunk capacity"):
                edges.targets(broken)

    def test_fixed_is_unchanged_on_both(self):
        row = next(r for r in synthetic() if r[:2] == (0, 327680))
        for arm in (4, 5):
            broken = list(row)
            broken[arm] += 1
            self.assertFalse(edges.violations([broken]))
            with self.assertRaisesRegex(ValueError, "fixed capacity"):
                edges.targets([broken])

    def test_ceiling_still_distinguishes_one_byte(self):
        for cap in (393216, 4194304):
            n = cap // 2
            rows = [(1, n, 0, 0, cap, cap), (1, n + 1, 0, 0, cap, cap)]
            edges.targets(rows)
            self.assertEqual(edges.violations(rows),
                             [(arm, 1, n, 0, cap, cap - 1) for arm in ("guard", "chunk")])

    def test_unobserved_early_growth(self):
        # Different growth histories can fit the old ceiling below 24 KiB.
        row = next(r for r in synthetic() if r[:2] == (1, 24575))
        altered = [(*row[:-1], 32768)]
        edges.targets(altered)
        self.assertFalse(edges.violations(altered))

    def test_records_both_columns_before_rejection(self):
        rows = list(synthetic())
        arms = [Path("guard"), Path("chunk")]
        columns = [[r[i] for r in rows] for i in (4, 5)]
        with TemporaryDirectory() as tmp, patch.object(edges, "PINS", PINS), \
             patch.object(edges.sizes.credit, "pins", side_effect=[[x] for x in PINS * 2]), \
             patch.object(edges.sizes, "collect", side_effect=columns):
            path = Path(tmp) / "body.csv"
            edges.capture(arms, path)
            with redirect_stdout(StringIO()):
                self.assertEqual(edges.replay(path), 1)
            self.assertEqual(edges.checked(path), rows)
            with self.assertRaisesRegex(ValueError, "wrong diagnostics"):
                edges.checked(path, PINS[::-1])
            lines = path.read_text().splitlines()
            altered = lines[2].split(",")
            altered[3] = "99"
            path.write_text("\n".join([*lines[:2], ",".join(altered), *lines[3:]]))
            with self.assertRaisesRegex(ValueError, "unexpected upload"):
                edges.checked(path)
            path.write_text("\n".join(lines[:-1]))
            with self.assertRaises(ValueError):
                edges.checked(path)
