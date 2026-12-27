import csv
from itertools import product
import unittest

from .report import HERE, controls, gates
from .run import BODIES, MODES, SIZES, packets, schedule


class Replies(unittest.TestCase):
    def test_unique_cells(self):
        self.assertEqual(len(set(schedule())), 60)
        self.assertCountEqual(schedule(), product(range(1, 6), SIZES, ("borrow", "borrow2", "cache", "cache2")))

    def test_width_and_choices(self):
        for kind, size in SIZES.items():
            batch = packets(kind)
            wrong = packets(kind, True)
            self.assertEqual(len(batch), 64)
            self.assertEqual(sum(a != b for a, b in zip(batch, wrong)), 0 if kind == "short" else 10)
            for i, (wire, reply, last) in enumerate(batch):
                self.assertEqual(last, i == 63)
                self.assertEqual(b"Connection: close" in wire, last)
                self.assertEqual(wire.count(b"\r\n") - 2, 1 + last if kind == "short" else 50)
                self.assertEqual(len(reply), size)
                self.assertEqual(reply[:3], BODIES[0 if kind == "short" else i % 6])
                if size == 65536:
                    self.assertEqual(reply[3:], (bytes(range(256)) * 256)[3:])

    def test_alias_is_observable(self):
        lines = (HERE / "controls.txt").read_text().splitlines()
        controls(lines)
        pieces = lines[-1].split()
        # Same number of errors but the wrong body, a count alone would miss it.
        correct = lines[-2].split()[-1]
        n = correct.index("4")
        pieces[-1] = pieces[-1][:n] + "2" + pieces[-1][n + 1:]
        self.assertEqual(sum(x != y for x, y in zip(correct, pieces[-1])), 4)
        lines[-1] = " ".join(pieces)
        with self.assertRaisesRegex(ValueError, "wrong response"):
            controls(lines)

    def test_object_cost(self):
        with (HERE / "objects.csv").open() as stream:
            cases = product((3, 65536), MODES, (64, 1, 6, 7, 8, 64, 4096))
            for i, (row, case) in enumerate(zip(csv.reader(stream), cases, strict=True)):
                size, mode, count, setup, calls = row
                self.assertEqual((int(size), mode, int(count)), case)
                if mode == "cache":
                    self.assertEqual((int(setup), int(calls)), (632 if i == 7 else 552, 0))
                else:
                    self.assertEqual((int(setup), int(calls)), (0, 72 * int(count)))

    def test_strict_spread(self):
        self.assertTrue(gates([89, 90], [100, 109]))
        self.assertFalse(gates([89, 90], [100, 110]))
        self.assertFalse(gates([80, 91], [100, 101]))
