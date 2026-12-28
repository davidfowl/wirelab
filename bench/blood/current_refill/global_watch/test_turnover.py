"""Adversarial clock and identity edits on one real waiter."""
from copy import deepcopy
from dataclasses import astuple, replace
import gzip
import json
from pathlib import Path
import unittest

from . import turnover as hand

HERE = Path(__file__).parent


class Turnover(unittest.TestCase):
    def test_archives(self):
        for reverse, name in ((False, "turnover"), (True, "turnover-reverse")):
            self.assertEqual(hand.replay(HERE / (name + ".jsonl.gz"), reverse), 1)

    def test_owner_is_not_first_sender(self):
        with gzip.open(HERE / "turnover.jsonl.gz", "rt") as stream:
            row = list(map(json.loads, stream))[3]
        times, before, after = hand.associate(row)
        self.assertGreater(times[2], times[1])
        self.assertLess(before, times[6])
        # The time at which the driver records close returning can even
        # follow the waiter's reply. Requiring it before vacate is wrong.
        self.assertGreater(after, times[-1])

    def test_bad_links(self):
        with gzip.open(HERE / "turnover.jsonl.gz", "rt") as stream:
            row = list(map(json.loads, stream))[3]
        start = row["trace"]["waiter"]["start"]
        marks = [hand.Visit(*map(int, line.split())) for line in row["marks"]]
        waiter, = [v for v in marks if v.accepted >= start]
        for faulty, reason in ((replace(waiter, previous=0), "predecessor"),
                               (replace(waiter, part=1-waiter.part), "predecessor"),
                               (replace(waiter, freed=waiter.took+1), "order"),
                               (replace(waiter, entered=waiter.got+1), "clocks")):
            edited = deepcopy(row)
            edited["marks"][marks.index(waiter)] = " ".join(map(str, astuple(faulty)))
            with self.subTest(change=reason), self.assertRaisesRegex(ValueError, reason):
                hand.associate(edited)
        row["closes"].clear()
        with self.assertRaisesRegex(ValueError, "client close"):
            hand.associate(row)
