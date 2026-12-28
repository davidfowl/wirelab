"""Synthetic transfer logs. Reverse emission is independent of visit order."""
from contextlib import redirect_stdout
from io import StringIO
import json
import unittest
from unittest.mock import patch

from . import dispatch_width, four_marks, relay_marks


def packet(offset=0, *, part=3, serial=1, start=10, count=2, seats=(7, 6, 5, 4), sent=1):
    worker = (part + offset) % 4
    stamp = offset + 1
    lines = [f"send {part} {serial} {count} {offset} {stamp} {sent} " + " ".join(map(str, seats))]
    if sent:
        for i, seat in enumerate(seats):
            t = start + 2 * i
            lines.append(f"direct {part} {serial} {offset} {worker} {stamp} {t} {i} {seat} {t+2}")
    return lines


def row(lines):
    placement = dict(client=[dispatch_width.MASK], server=[dispatch_width.MASK])
    return dict(server="synthetic", arm="four", peers=relay_marks.PEERS, checked=3 * relay_marks.PEERS,
                window=[1, 100], stopped=placement, after=placement, marks=lines)


class FourMarks(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(four_marks, "PIN", "synthetic"))
        self.enterContext(redirect_stdout(StringIO()))
        self.first = packet()
        self.second = packet(1, start=11, seats=(3, 2, 1, 0))

    def check(self, lines):
        return four_marks.replay(row(lines))

    def test_complete(self):
        lines = self.first + self.second
        self.assertEqual(self.check(lines[::-1]), 0)
        with patch.object(dispatch_width, "ARMS", {"four": four_marks}):
            self.assertEqual(dispatch_width.replay([json.dumps(row(lines))], False), 0)

    def test_four_mandatory_in_pop_order(self):
        for i in range(1, 5):
            with self.assertRaisesRegex(ValueError, "unmatched guests"):
                self.check(self.first[:i] + self.first[i+1:] + self.second)
            with self.assertRaisesRegex(ValueError, "direct attempt"):
                self.check(self.first + [self.first[i]] + self.second)
        with self.assertRaisesRegex(ValueError, "unmatched guests"):
            self.check([self.first[0].replace("5 4", "4 5")] + self.first[1:] + self.second)
        with self.assertRaisesRegex(ValueError, "order"):
            self.check([line.replace("12 1 6 14", "18 1 6 20") for line in self.first] + self.second)
        with self.assertRaisesRegex(ValueError, "unmatched packet"):
            self.check(self.first[:1] + self.second)

    def test_refusal_restores_whole_stack(self):
        refused = packet(sent=0)
        self.assertEqual(self.check(refused + packet(1)), 1)
        for seats in ((7, 6, 4, 5), (7, 6, 5, 8)):
            with self.assertRaisesRegex(ValueError, "refused seats"):
                self.check(refused + packet(1, seats=seats))
        with self.assertRaisesRegex(ValueError, "unmatched packet"):
            self.check(refused + self.first[1:] + packet(1))

    def test_seat_ownership(self):
        for seats in ((7, 6, 5, 7), (7, 6, 5, 128), (7, 6, 5)):
            with self.assertRaisesRegex(ValueError, "offered seats"):
                self.check(packet(seats=seats))
        with self.assertRaisesRegex(ValueError, "already transferred"):
            self.check(self.first + packet(1, seats=(3, 2, 1, 4), sent=0))
        # A later publication can use the same seat, after release.
        again = packet(serial=2, count=1, start=18)
        self.assertEqual(self.check(self.first + self.second + again), 0)
        with self.assertRaisesRegex(ValueError, "overlap"):
            self.check(self.first + self.second + packet(serial=2, count=1, start=17))

    def test_borrows(self):
        base = self.first + self.second
        extra = [f"visit 3 1 0 3 1 {20+i} 1 {i} {40+i} {21+i}" for i in range(4, 8)]
        self.assertEqual(self.check(base + extra), 0)
        for i in (3, 8):
            with self.assertRaisesRegex(ValueError, "borrow attempt"):
                self.check(base + [f"visit 3 1 0 3 1 24 1 {i} 42 25"])
        with self.assertRaisesRegex(ValueError, "attempt sequence"):
            self.check(base + extra[1:])

    def test_interleaved_packets(self):
        first = packet(count=1)
        second = packet(count=1, serial=2, start=18)
        with self.assertRaisesRegex(ValueError, "interleaved packets"):
            self.check(first + second + ["visit 3 1 0 3 1 26 1 4 42 27"])

    def test_same_publication_only(self):
        self.assertEqual(self.check(packet(count=1) + packet(part=0, count=1)), 1)
        self.assertEqual(self.check(self.first + packet(1, start=18, seats=(3, 2, 1, 0))), 1)
        # Partial visits straddling either boundary earn no overlap.
        data = row(self.first + self.second)
        data["window"] = [10, 12]
        self.assertEqual(four_marks.replay(data), 1)
