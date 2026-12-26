"""Challenge the retained schedules without relying on elapsed-time thresholds."""
import json
import unittest

from .run import HERE, check, schedule


def rows():
    return list(map(json.loads, (HERE / "results.jsonl").read_text().splitlines()))


def swap(row, kind, left, right):
    for event in row["events"]:
        if event["kind"] == kind and event["id"] in (left, right):
            event["id"] = right if event["id"] == left else left


class StartupTests(unittest.TestCase):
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
