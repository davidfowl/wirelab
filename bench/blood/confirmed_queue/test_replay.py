from collections import Counter
from contextlib import redirect_stdout
from io import StringIO
import unittest

from . import compressed, controls, replay
from .build import CONTROL, REARM, REUSE, SHORT
from .replay import HERE, MS, PINS, rows


class ConfirmedQueue(unittest.TestCase):
    def test_all_failures_retained(self):
        with redirect_stdout(StringIO()):
            failures = replay.review()
        self.assertEqual(Counter(f[0] for f in failures), {
            "first": 6, "reverse": 7, "repeat": 1, "guard": 1, "hold": 12,
            "close": 2, "review": 3, SHORT: 2})
        original = [f[2] for f in failures if f[0] in ("first", "reverse") and f[1][0] == CONTROL]
        self.assertEqual(sum(len(p["late"]) for p in original), 24)
        self.assertIn(("reverse", (SHORT, 70, 8), {"unannounced": [6],
                       "reuse": [[0, 1, 2, 3, 4, 6, 7], 0, "AssertionError(b'')"]}), failures)
        for name, case, *_ in failures:
            if name in ("close", "review"):
                self.assertEqual(case, (REUSE, 15))

    def test_exact_overhead_budget(self):
        samples, expected = [], []
        for k in range(1, 8):
            for offset in (-1, 0, 1):
                samples.append((k, k*50*MS+offset, 1_000*MS+offset))
                expected.append(offset < 0)
        self.assertEqual(replay.certify(samples), expected)

    def test_bad_trace(self):
        for tag, field in (("T", 1), ("N", 2), ("R", 2), ("W", 3)):
            with self.subTest(tag=tag):
                row = next(rows(HERE/"trace.jsonl"))
                next(e for e in row["events"] if e[0] == tag)[field] = 0
                with self.assertRaises(ValueError):
                    replay.measured(row)

    def test_single_waiter_and_pipeline(self):
        for index, field, value in ((1, "closed", [0, 1]), (4, "cut", 1), (2, "noticed", 1)):
            data = list(rows(HERE/"rearm-controls.jsonl"))
            data[index]["observed"][field] = value
            with self.assertRaises(ValueError):
                controls.replay(data, PINS[REARM])

    def test_lost_reuse_and_late_reply(self):
        row = next(rows(HERE/"rearm.jsonl"))
        point = (REARM, 20, 0)
        self.assertFalse(replay.check(row, point))
        row["reused"] = 7
        self.assertIn("reuse", replay.check(row, point))
        stamp = row["stamps"][0]
        stamp[-1] = stamp[0]+1000*MS
        self.assertEqual(replay.check(row, point)["late"], [1])

    def test_compressed_checks_every_newcomer(self):
        row = next(rows(HERE/"close.jsonl"))
        row["newcomers"][-1] = "closed"
        self.assertFalse(compressed.check(row, (REUSE, 0), PINS[REUSE]))
        row["delay"] = 15
        with self.assertRaisesRegex(ValueError, "schedule"):
            compressed.check(row, (REUSE, 15), PINS[REUSE])
