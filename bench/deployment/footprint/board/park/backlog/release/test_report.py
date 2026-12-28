"""Offline controls for individual dial clocks and the warmup gate."""
from copy import deepcopy
from unittest import TestCase

from .report import ARCHIVE, HERE, PEERS, SECOND, TARGET, check, classify, factors, full_until


class Intervals(TestCase):
    def group(self, *spans):
        return dict(dial_ns=TARGET, dials=list(spans) + [(0, 0)] * (PEERS - len(spans)))

    def test_long_wave_does_not_imply_long_dial(self):
        g = self.group((0, SECOND), (SECOND, 2 * SECOND), (2 * SECOND, TARGET))
        self.assertEqual(classify(g), (1, 1, PEERS - 2, 0))

    def test_four_lanes(self):
        g = self.group(*[(0, SECOND + i) for i in range(1, 5)], (SECOND + 1, TARGET))
        self.assertEqual(classify(g), (1, 4, PEERS - 5, 5))
        self.assertEqual(full_until(g), SECOND + 1)
        g["dials"][4] = (SECOND, TARGET)
        with self.assertRaisesRegex(ValueError, "simultaneous"):
            classify(g)

    def test_malformed_interval(self):
        for span in ((True, 2), (-1, 0), (1, 0), (0, TARGET + 1), (0, 1.1)):
            with self.subTest(span=span), self.assertRaises(ValueError):
                classify(self.group(span))


class Recording(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pins, cls.rows = factors.read(HERE / "trials.jsonl")

    def test_all_recorded(self):
        self.assertEqual(self.pins, ARCHIVE)
        groups = check(self.pins, self.rows)
        self.assertEqual(len(groups), 54)
        for g in groups:
            self.assertEqual(sum(classify(g)[:3]), PEERS)
            self.assertFalse(any(SECOND < start < full_until(g) and start < end
                                 for start, end in g["dials"]))

    def test_missing_and_repeated_intervals(self):
        rows = deepcopy(self.rows)
        first, second, _ = rows[0]["cycles"]
        first["dials"].pop()
        with self.assertRaisesRegex(ValueError, "incomplete"):
            check(self.pins, rows)
        first.update({k: second[k] for k in ("dial_ns", "permit_ns", "released_ns")})
        first["dials"] = second["dials"][::-1]
        with self.assertRaisesRegex(ValueError, "repeated dial"):
            check(self.pins, rows)

    def test_order(self):
        rows = deepcopy(self.rows)
        g = rows[0]["cycles"][0]
        for permit, release in [(g["dial_ns"] - 1, TARGET), (TARGET, TARGET - 1), (TARGET + 1, TARGET)]:
            g.update(permit_ns=permit, released_ns=release)
            with self.subTest(permit=permit, release=release), self.assertRaisesRegex(ValueError, "warmup"):
                check(self.pins, rows)
