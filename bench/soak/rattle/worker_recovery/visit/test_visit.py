"""Retain the original limits and exercise the projection's blind spot."""
from copy import deepcopy
from unittest import TestCase

from . import measure, probe, replay


class Widths(TestCase):
    @staticmethod
    def trial(arm, kind="fixed", length=16384):
        wire, expected, head = probe.pair(kind, length, {length: 0})
        cap = probe.ARMS[arm]
        calls = [[cap, head]] + [[cap, 4096] for _ in range(length // 4096)]
        remaining = len(wire) - length - head
        calls.append([cap, remaining])
        return [[kind, length, calls]], [(kind, length, wire, expected, head)]

    def test_ambiguous_same_width(self):
        rows, cases = self.trial("eight", "many")
        self.assertEqual(len(list(replay.projection(8192, rows, cases))), 6)
        # The first 8192 offer would be too early on a 4096 reader.
        with self.assertRaisesRegex(ValueError, "payload interval"):
            list(replay.projection(4096, rows, cases))

    def test_direct_control(self):
        rows, cases = self.trial("four")
        rows[0][2][3][0] = 8192
        self.assertEqual(len(list(replay.projection(4096, rows, cases))), 6)
        for kind, index in (("fixed", 2), ("fixed", 4), ("many", 3)):
            changed, cases = self.trial("four", kind)
            changed[0][2][index][0] = 8192
            with self.subTest(mode=kind, index=index), self.assertRaisesRegex(ValueError, "payload interval"):
                list(replay.projection(4096, changed, cases))

    def test_missing_read(self):
        rows, cases = self.trial("four")
        rows[0][2].pop()
        with self.assertRaisesRegex(ValueError, "incomplete pair"):
            list(replay.projection(4096, rows, cases))

    def test_changed_read(self):
        rows, cases = self.trial("four")
        rows[0][2][1][1] = 4097
        with self.assertRaisesRegex(ValueError, "read width"):
            list(replay.projection(4096, rows, cases))
