"""Synthetic controls for single-guest transfers over a shared channel."""
from contextlib import redirect_stdout
from io import StringIO
import json
import unittest
from unittest.mock import patch

from . import dispatch_width, relay_marks, shared_marks


def row(lines):
    placement = dict(client=[dispatch_width.MASK], server=[dispatch_width.MASK])
    return dict(server="synthetic", arm="shared", peers=relay_marks.PEERS,
                checked=3 * relay_marks.PEERS, stopped=placement, after=placement,
                window=[1, 100], marks=lines)


def publication(limit=4, *, stop=None):
    marks = []
    for i in range(limit):
        stamp, seat = 1 + 3 * i, 100 - i
        marks.append(f"send 0 1 {limit} {i} {stamp} {int(i != stop)} {seat}")
        if i == stop:
            break
        start = stamp + 1
        marks.append(f"direct 0 1 {i} {3 - i % 2} {stamp} {start} {seat} {start+5}")
    return marks


class SharedMarks(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(shared_marks, "PIN", "synthetic"))
        self.log = self.enterContext(redirect_stdout(StringIO()))

    def check(self, lines):
        return shared_marks.replay(row(lines))

    def test_bounds_and_dynamic_worker(self):
        for limit in (4, 8, 12, 16):
            for stop in [*range(limit), None]:
                lines = publication(limit, stop=stop)
                self.assertEqual(self.check(lines[::-1]), int(stop in (0, 1)))
        with patch.object(dispatch_width, "ARMS", {"shared": shared_marks}):
            self.assertEqual(dispatch_width.replay([json.dumps(row(publication()))], False), 0)

    def test_fixture(self):
        for change in [dict(server="other"), dict(failure="exit"), dict(peers=1),
                       dict(checked=575), dict(window=[12, 12])]:
            with self.assertRaises(ValueError):
                shared_marks.replay(dict(row(publication()), **change))

    def test_terminal_refusal(self):
        with self.assertRaisesRegex(ValueError, "continued after refusal"):
            self.check(publication(stop=1) + publication()[4:])
        with self.assertRaisesRegex(ValueError, "missing or refused"):
            self.check(publication(stop=1) + [publication()[3]])
        with self.assertRaisesRegex(ValueError, "incomplete publication"):
            self.check(publication()[:-2])

    def test_transfer_identity(self):
        good = publication()
        for index in (0, 1):
            with self.assertRaisesRegex(ValueError, "duplicate"):
                self.check(good + [good[index]])
        with self.assertRaisesRegex(ValueError, "missing or refused"):
            self.check(good[:-1])
        for mutation in ("direct 0 1 1 2 4 5 98 10", "direct 0 1 1 2 3 5 99 10"):
            with self.assertRaisesRegex(ValueError, "unmatched guest"):
                self.check(good[:3] + [mutation] + good[4:])
        with self.assertRaisesRegex(ValueError, "unexpected mark"):
            self.check(good + ["visit 0 1 0 3 1 30 2 1 8 40"])

    def test_offer_order(self):
        good = publication()
        for mutation in ("send 0 1 8 1 4 1 99", "send 0 1 5 1 4 1 99",
                         "send 0 1 4 1 4 1 128", "send 0 1 4 1 4 1 100"):
            with self.assertRaises(ValueError):
                self.check(good[:2] + [mutation] + good[3:])
        with self.assertRaisesRegex(ValueError, "offset sequence"):
            self.check(good[2:])
        with self.assertRaisesRegex(ValueError, "donor send order"):
            self.check(good + ["send 0 2 4 0 9 0 44"])

    def test_worker_and_clock(self):
        good = publication()
        for mutation in ("direct 0 1 1 4 4 5 99 10", "direct 0 1 1 2 4 3 99 10",
                         "direct 0 1 1 2 4 5 99 5", "direct 0 1 1 3 4 5 99 10"):
            with self.assertRaises(ValueError):
                self.check(good[:3] + [mutation] + good[4:])

    def test_reuse_and_exclusive_ownership(self):
        first = publication(stop=1)
        second = ["send 0 2 4 0 5 1 100", "send 0 2 4 1 6 0 101"]
        with self.assertRaisesRegex(ValueError, "overlap"):
            self.check(first + second + ["direct 0 2 0 2 5 6 100 10"])
        self.assertEqual(self.check(first + second + ["direct 0 2 0 2 5 7 100 10"]), 1)

    def test_same_publication_only(self):
        first = publication(stop=1)
        for part, serial in ((0, 2), (1, 1)):
            tag = f"{part} {serial}"
            self.assertEqual(self.check(first + [f"send {tag} 4 0 4 1 99",
                                                 f"direct {tag} 0 0 4 5 99 10",
                                                 f"send {tag} 4 1 6 0 98"]), 1)
        self.assertEqual(shared_marks.replay(dict(row(publication()), window=[2, 9])), 1)
        self.assertIn("complete visits 1 peak for one publication 1", self.log.getvalue())
