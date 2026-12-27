"""Replay the three populations separately. Only the third measures overlap."""
from itertools import permutations
import json
import unittest

from . import compare, race, single


def recorded(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


class Reservation(unittest.TestCase):
    def test_handoff(self):
        race.verify(recorded(race.ARCHIVE), race.PIN)

    def test_invalid_handoff(self):
        for fault in ("workers", "served", "released", "reply", "expiry", "pin"):
            rows = recorded(race.ARCHIVE)
            events = rows[0]["events"]
            if fault == "workers":
                events[6][1] = events[7][1]
            elif fault == "served":
                events[10][1] = events[11][1]
            elif fault == "released":
                del events[11]
            elif fault == "reply":
                events[9][2] = 0
            elif fault == "expiry":
                events[10][0] = "expired"
            else:
                rows[0]["sha256"] = compare.PINS["guard"]
            with self.subTest(fault=fault), self.assertRaises(ValueError):
                race.verify(rows, race.PIN)

    def test_last_worker(self):
        folder = compare.HERE / "single"
        self.assertEqual(len(single.verify(folder)), 16)
        idle, guard = recorded(folder / "waits.jsonl")
        self.assertEqual(single.verify_waits(idle["events"], "idle"), [[8388608], []])
        self.assertEqual(single.verify_waits(guard["events"], "guard"), [[], []])
        with self.assertRaisesRegex(ValueError, "unmapped storage"):
            single.verify_waits(idle["events"], "guard")
        events = guard["events"]
        events.remove(["wait", 500, 0])
        with self.assertRaisesRegex(ValueError, "two quiet intervals"):
            single.verify_waits(events, "guard")

    def test_all_orders(self):
        plan = list(compare.schedule())
        self.assertEqual(len(plan), 18)
        orders = []
        for block in range(1, 7):
            order = tuple(arm for n, arm, reverse in plan if n == block and reverse == (block > 3))
            orders.append(order)
        self.assertCountEqual(orders, permutations(compare.ARMS))
        for half in (orders[:3], orders[3:]):
            for position in zip(*half, strict=True):
                self.assertCountEqual(position, compare.ARMS)

    def test_overlap(self):
        rows = list(compare.verify(compare.HERE / "runs"))
        self.assertEqual(len(rows), 36)
        for row in rows:
            self.assertEqual((row["served"], row["errors"]), (324, 0))
