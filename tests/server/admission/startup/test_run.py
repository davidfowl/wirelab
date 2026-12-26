"""Challenge the retained schedules without relying on elapsed-time thresholds."""
import json
import unittest
from functools import partial

from .run import HERE, check as check_current, schedule


def rows():
    return list(map(json.loads, (HERE / "results.jsonl").read_text().splitlines()))


def swap(row, kind, left, right):
    for event in row["events"]:
        if event["kind"] == kind and event["id"] in (left, right):
            event["id"] = right if event["id"] == left else left


check = partial(check_current, legacy=True)


class HistoricalStartupTests(unittest.TestCase):
    def test_captures(self):
        cases = [(arm, trial) for arm in (False, True) for trial in schedule()]
        for row, (arm, trial) in zip(rows(), cases, strict=True):
            self.assertEqual((row["mode"], row["length"], row["trial"]), trial)
            result = check(row, arm)
            if trial[0] == "immediate":
                self.assertEqual(result["atB"], trial[1])
                if arm:
                    self.assertEqual(result["atSlot"], trial[1])
            elif trial[0] == "held":
                self.assertEqual(result["atB"], 1)

    def test_reversed_response(self):
        row = rows()[6]
        swap(row, "reply", "a98", "a99")
        with self.assertRaisesRegex(ValueError, "reordered"):
            check(row, False)

    def test_wrong_peer(self):
        row = rows()[42]
        swap(row, "accept", "a0", "c0")
        with self.assertRaisesRegex(ValueError, "unexpected accept"):
            check(row, True)

    def test_held_slot_reused(self):
        row = rows()[33]
        swap(row, "accept", "b1", "b0")
        with self.assertRaisesRegex(ValueError, "held slot reused"):
            check(row, True)

    def test_peak(self):
        row = rows()[-1]
        row["peak"] = 3
        with self.assertRaisesRegex(ValueError, "admission"):
            check(row, True)

    def test_clock(self):
        row = rows()[0]
        row["events"][-1]["tick"] = 0
        with self.assertRaisesRegex(ValueError, "clock"):
            check(row, False)

    def test_reader_before_connect(self):
        row = rows()[0]
        events = row["events"]
        read = next(e for e in events if e["kind"] == "read" and e["id"] == "b")
        events.remove(read)
        read["tick"] = events[0]["tick"]
        events.insert(0, read)
        with self.assertRaisesRegex(ValueError, "client lifetime"):
            check(row, False)

    def test_second_accept_inside_callback(self):
        row = rows()[24]
        events = row["events"]
        accept = next(e for e in events if e["kind"] == "accept" and e["id"] == "b0")
        events.remove(accept)
        pos = next(i for i, e in enumerate(events) if e["kind"] == "exit")
        accept["tick"] = events[pos]["tick"]
        events.insert(pos, accept)
        with self.assertRaisesRegex(ValueError, "slot still serving"):
            check(row, True)


class GatedStartupTests(unittest.TestCase):
    def setUp(self):
        self.rows = list(map(json.loads, (HERE / "gated.jsonl").read_text().splitlines()))

    def test_captures(self):
        cases = [(arm, trial) for arm in (False, True) for trial in schedule()]
        for row, (arm, trial) in zip(self.rows, cases, strict=True):
            self.assertEqual((row["mode"], row["length"], row["trial"]), trial)
            result = check_current(row, arm)
            if arm:
                self.assertEqual(result["atSlot"], 0)

    def test_no_preferred_worker(self):
        row = self.rows[33]
        for e in row["events"]:
            if e["kind"] in ("slot", "attempt", "accept"):
                e["id"] = e["id"][:-1] + str(1 - int(e["id"][-1]))
        check_current(row, True)

    def test_b_can_enter_before_held_a(self):
        row = self.rows[9]
        events = row["events"]
        b = next(e for e in events if e["kind"] == "enter" and e["id"] == "b1")
        events.remove(b)
        pos = next(i for i, e in enumerate(events) if e["kind"] == "enter")
        b["tick"] = events[pos]["tick"]
        events.insert(pos, b)
        self.assertEqual(check_current(row, False)["atB"], 0)

    def test_publication_before_full_pool(self):
        row = self.rows[24]
        events = row["events"]
        publish = next(e for e in events if e["kind"] == "publish")
        events.remove(publish)
        pos = next(i for i, e in enumerate(events) if e["kind"] == "slot" and e["id"] == "1")
        publish["tick"] = events[pos]["tick"]
        events.insert(pos, publish)
        with self.assertRaisesRegex(ValueError, "pool publication order"):
            check_current(row, True)

    def test_attempt_before_publication(self):
        row = self.rows[24]
        events = row["events"]
        attempt = next(e for e in events if e["kind"] == "attempt")
        events.remove(attempt)
        pos = next(i for i, e in enumerate(events) if e["kind"] == "publish")
        attempt["tick"] = events[pos]["tick"]
        events.insert(pos, attempt)
        with self.assertRaisesRegex(ValueError, "early accept attempt"):
            check_current(row, True)

    def test_attempt_missing(self):
        row = self.rows[33]
        row["events"] = [e for e in row["events"] if e["kind"] != "attempt"]
        with self.assertRaisesRegex(ValueError, "missing accept attempt"):
            check_current(row, True)

    def test_wrong_pool_size(self):
        row = self.rows[-1]
        row["capacity"] = 3
        with self.assertRaisesRegex(ValueError, "wrong listener capacity"):
            check_current(row, True)
