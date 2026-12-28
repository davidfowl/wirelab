"""A wider placement still owes each original overlap witness."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import unittest

from . import dispatch_width


def rows():
    return list(map(json.loads, Path(__file__).with_name("dispatch-width.jsonl").read_text().splitlines()))


def replay(data, reverse=False):
    with redirect_stdout(StringIO()) as log:
        result = dispatch_width.replay(map(json.dumps, data), reverse)
    return result, log.getvalue()


class DispatchWidth(unittest.TestCase):
    def test_two_misses(self):
        result, log = replay(rows())
        self.assertEqual(result, 1)
        for n in (12, 4):
            self.assertIn(f"complete visits {n} peak for one publication 1", log)

    def test_placement(self):
        for arm in (0, 1):
            for when in ("stopped", "after"):
                for who in ("client", "server"):
                    data = rows()
                    data[arm][when][who].append([0, 1])
                    with self.assertRaisesRegex(ValueError, "placement"):
                        replay(data)

    def test_complete_order(self):
        data = rows()
        for broken in (data[::-1], data[:1], data + data):
            with self.assertRaises(ValueError):
                replay(broken)
        self.assertEqual(replay(data[::-1], reverse=True)[0], 1)
        data[1]["server"] = data[0]["server"]
        with self.assertRaisesRegex(ValueError, "capture"):
            replay(data)

    def test_preserve_either_miss(self):
        hint, transfer = rows()
        # A synthetic shared publication in each schema. All other
        # fields, including the CPU masks, come from the native rows.
        hint_pass = dict(hint, window=[1, 10], marks=[
            "send 0 1 2 0 1 1", "send 0 1 2 1 2 1",
            "visit 0 1 0 0 1 3 2 0 1 7", "visit 0 1 1 1 2 4 1 0 2 8"])
        transfer_pass = dict(transfer, window=[1, 10], marks=[
            "send 0 1 2 0 1 1 1", "send 0 1 2 1 2 1 2",
            "direct 0 1 0 0 1 3 1 7", "direct 0 1 1 1 2 4 2 8"])
        self.assertEqual(replay([hint_pass, transfer_pass])[0], 0)
        self.assertEqual(replay([hint_pass, transfer])[0], 1)
        self.assertEqual(replay([hint, transfer_pass])[0], 1)

    def test_reverse_distinct_rooms_cannot_pass_same_publication(self):
        path = Path(__file__).with_name("dispatch-width-review.jsonl")
        data = list(map(json.loads, path.read_text().splitlines()))
        result, log = replay(data, reverse=True)
        self.assertEqual(result, 1)
        self.assertEqual(log.count("peak for one publication 1"), 2)
        self.assertEqual([dispatch_width.room_overlap(row) for row in data], [93698, 0])

    def test_count_wall_time_once(self):
        row = dict(window=[1, 12], marks=[
            "direct 0 1 0 0 1 2 1 10", "direct 1 1 0 1 1 3 1 9",
            "visit 1 1 1 2 1 4 0 0 2 8", "direct 2 1 1 3 1 5 1 11",
            "direct 3 1 0 3 1 2 1 13"])
        # Count [3,10) once, ignore the incomplete room-three visit.
        self.assertEqual(dispatch_width.room_overlap(row), 7)
