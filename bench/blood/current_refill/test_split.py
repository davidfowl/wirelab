"""A faster reply cannot compensate for a missing owner or an early close."""
import json
from pathlib import Path
from unittest import TestCase

from . import split


def wave():
    ms = split.MS
    clients = []
    for port in range(8):
        sends = [0] + [(10 + i * 31 + port) * ms for i in range(40)]
        replies = [stamp + ms for stamp in sends]
        clients.append(dict(port=port, prefix=sends[:-1], sends=sends,
                            sent=[x + 1 for x in sends[1:]], replies=replies,
                            sleep=[[t, t + 30 * ms] for t in replies[1:]],
                            verified=replies[1:]))
    return dict(clients=clients, waiter=dict(port=99, start=220 * ms, connected=221 * ms,
                                            sent=222 * ms, received=1220 * ms))


class SplitTests(TestCase):
    def test_earliest_owner_and_last_pause(self):
        data = wave()
        data["clients"].reverse()
        counts = split.progress(data)
        self.assertEqual(counts["verified"], 328)
        self.assertEqual(counts["first_suffix_ms"], 999)
        self.assertEqual(counts["suffix_to_waiter_ms"], 1)
        self.assertEqual(counts["sleep_overrun_ms"], 0)

    def test_missing_pause(self):
        data = wave()
        data["clients"][0]["sleep"].clear()
        with self.assertRaisesRegex(ValueError, "missing pause"):
            split.progress(data)

    def test_extra_capacity(self):
        data = wave()
        data["waiter"]["received"] -= 2 * split.MS
        with self.assertRaisesRegex(ValueError, "before any final suffix"):
            split.progress(data)

    def test_early_announcement(self):
        data = wave()
        data["clients"][0].update(announced=[39], reconnected=[[39, 100]])
        with self.assertRaisesRegex(ValueError, "early close"):
            split.progress(data)

    def test_keep_both_ordinary_misses(self):
        self.check_series("split.jsonl", [0, 2])

    def test_final_suffix_already_late(self):
        self.check_series("split-repeat.jsonl", [0, 1, 4, 5])

    def check_series(self, name, misses):
        rows = list(map(json.loads, Path(__file__).with_name(name).read_text().splitlines()))
        a, b = split.STOCK, split.INTEGRATED
        self.assertEqual([r["sha256"] for r in rows], [a, b, b, a] * 2)
        self.assertEqual([r["traced"] for r in rows], [False] * 4 + [True] * 4)
        self.assertEqual([i for i, r in enumerate(rows) if not r["passed"]], misses)
        for r in rows:
            self.assertIs(r["passed"], r["waiter_ms"] < 1000)
            if r["traced"]:
                self.assertIs(r["first_suffix_ms"] < 1000, r["passed"])
                self.assertEqual(r["verified"], 328)
                self.assertEqual(r["announced"], r["reconnects"])
                self.assertAlmostEqual(r["first_suffix_ms"] + r["suffix_to_waiter_ms"], r["waiter_ms"])
