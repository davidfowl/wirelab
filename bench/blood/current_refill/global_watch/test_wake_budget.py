"""Challenge clock and arm attribution independently of the one-second verdict."""
from copy import deepcopy
import gzip
import json
from pathlib import Path
import unittest

from . import wake_budget as wake


class WakeBudget(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with gzip.open(Path(__file__).with_name("wake-budget.jsonl.gz"), "rt") as stream:
            cls.rows = list(map(json.loads, stream))
        cls.peer = cls.rows[2]["trace"]["clients"][0]

    def test_observations(self):
        outcomes = []
        for row, (n, arm) in zip(self.rows, wake.order(False), strict=True):
            timing, owners = wake.check(row, n, arm)
            outcomes.append(row["passed"])
            if arm == "both":
                first = min(owners, key=lambda item: item.attempt)
                self.assertEqual(first.attempt + timing["tail"], timing["elapsed"])
                self.assertEqual(first.overrun, timing["excess"])
        self.assertEqual(outcomes, [True, True, True, True, True, False, True, False, True])

    def test_reverse(self):
        outcomes = []
        with gzip.open(Path(__file__).with_name("wake-budget-reverse.jsonl.gz"), "rt") as stream:
            for line, (n, arm) in zip(stream, wake.order(True), strict=True):
                row = json.loads(line)
                timing, owners = wake.check(row, n, arm)
                outcomes.append(row["passed"])
                if not row["passed"]:
                    self.assertGreaterEqual(timing["elapsed"] - timing["tail"], wake.dispatch.LIMIT)
                    if arm == "both":
                        for field in ("wake", "restore", "worker"):
                            earliest = min(r.attempt - getattr(r, field) for r in owners)
                            self.assertGreaterEqual(earliest, wake.dispatch.LIMIT)
        self.assertEqual(outcomes, [False, False, True, False, False, True, True, False, False])

    def test_pin_and_arms(self):
        for key, bad in (("sha256", wake.PINS["plain"]), ("probe", None), ("name", "2"),
                         ("arm", "server"), ("passed", False), ("marks", [])):
            with self.subTest(key=key), self.assertRaises(ValueError):
                wake.check(dict(self.rows[2], **{key: bad}), "1", "both")
        wrong = deepcopy(self.rows[0])
        wrong["trace"]["clients"][0]["markers"] = []
        with self.assertRaisesRegex(ValueError, "client clocks"):
            wake.check(wrong, "1", "plain")

    def test_bad_pauses(self):
        for problem in ("missing", "trailing", "deadline", "bracket", "cpu", "backward", "reset"):
            peer = deepcopy(self.peer)
            stamps = peer["markers"]
            if problem == "missing":
                stamps.pop()
            elif problem == "trailing":
                stamps[-1][2] = stamps[-1][1] - 1
            elif problem == "deadline":
                stamps[1][1] -= 1
            elif problem == "bracket":
                stamps[1][3] = stamps[1][2] - 1
            elif problem == "cpu":
                stamps[1][5] = stamps[1][4] - stamps[1][3] + 1
            elif problem == "backward":
                stamps[1][6] = stamps[1][7] + 1
            else:
                stamps[0][7] = stamps[1][6] + 1
            with self.subTest(problem=problem), self.assertRaises(ValueError):
                wake.pauses(peer)

    def test_interior_clock_limit(self):
        # An order-preserving shift can move time between the wake and
        # wrapper intervals without changing the total. No independent
        # observation of wakeup exists between the two native samples.
        peer = deepcopy(self.peer)
        original = wake.pauses(peer)
        stamp = max(peer["markers"][:-1], key=lambda m: m[3] - m[2])
        self.assertGreater(stamp[3], stamp[2])
        stamp[2] += 1
        shifted = wake.pauses(peer)
        self.assertEqual(shifted, (original[0]+1, original[1], original[2]-1, *original[3:]))

    def test_late_accounting(self):
        # schedstat may post earlier wait time in this interval. Keep
        # the delta, but it must never inflate any wall-clock duration.
        peer = deepcopy(self.peer)
        original = wake.pauses(peer)
        for mark in peer["markers"]:
            mark[6] += 10**9
            mark[7] += 10**9
        peer["markers"][0][6] -= 10**9
        adjusted = wake.pauses(peer)
        self.assertEqual(original[:-1], adjusted[:-1])
        self.assertEqual(original[-1] + 10**9, adjusted[-1])
        peer["markers"][-1][7] += 10**9
        self.assertEqual(wake.pauses(peer), adjusted)
