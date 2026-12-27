from collections import Counter
from contextlib import redirect_stdout
from io import StringIO
import json
import unittest

from . import replay


def fourth():
    return next(row for row in map(json.loads, (replay.HERE/"trace.jsonl").read_text().splitlines())
                if row["count"] == 4)


class AnnouncedTurn(unittest.TestCase):
    def test_preserve_misses(self):
        with redirect_stdout(StringIO()):
            missed = replay.review()
        self.assertEqual(len(missed), 33)
        totals = Counter()
        for order, phase, k, late in missed:
            totals[order] += len(late)
            if order.startswith(("ordered", "early")) or order == "review":
                self.assertEqual(late, {1: [6, 7, 8], 3: [8]}[k])
            elif phase == 20:
                self.assertEqual(late, {1: [5, 6, 7, 8], 3: [7, 8], 4: [8]}[k])
            else:
                self.assertEqual(late, {1: [6, 7, 8], 3: [8]}[k])
        self.assertEqual([totals[key] for key in replay.ORDERS], [11, 11, 7, 7, 8, 8, 1, 8, 8])

    def test_exact_deadline_fails(self):
        row = fourth()
        s = row["stamps"][-1]
        delta = s[-1] - s[0] - replay.run.WINDOW
        s[2:] = [stamp - delta for stamp in s[2:]]
        self.assertEqual(replay.check(row, (replay.TRACE, 20, 4)), [8])
        s[-1] -= 1
        self.assertEqual(replay.check(row, (replay.TRACE, 20, 4)), [])

    def test_missing_close(self):
        row = fourth()
        row["returns"][0][4] = False
        with self.assertRaisesRegex(ValueError, "announced close"):
            replay.check(row, (replay.TRACE, 20, 4))

    def test_event_links(self):
        for tag, field, why in (("N", 3, "retired owner"), ("T", 4, "decision"),
                                ("R", 5, "turn"), ("W", 3, "worker clock")):
            with self.subTest(tag=tag):
                row = fourth()
                event = next(e for e in row["events"] if e[0] == tag)
                event[field] = 0
                with self.assertRaisesRegex(ValueError, why):
                    replay.trace(row)

    def test_lean_boundary(self):
        # The two first-scan constraints tie. With k=3 the last decision
        # is exactly 1 s after a connect 50 ms after the idle stamp.
        args = (3, 100, 200000100)
        with redirect_stdout(StringIO()):
            replay.certify([(args, 1050000100, 50000100)])
            with self.assertRaisesRegex(ValueError, "bound exceeds"):
                replay.certify([(args, 1050000099, 50000100)])
