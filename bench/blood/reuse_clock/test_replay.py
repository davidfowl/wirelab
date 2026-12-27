from contextlib import redirect_stdout
from copy import deepcopy
from io import StringIO
import unittest

from . import replay


class ReuseClock(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.paused = list(replay.rows(replay.HERE/"control.jsonl.gz"))

    def test_records_still_fail(self):
        with redirect_stdout(StringIO()):
            failures = replay.review()
        self.assertEqual(failures[:4], [
            ("control", "client", True, 2, 0), ("control", "watch", True, 1, 0),
            ("control", "watch", False, 0, 1), ("control", "client", False, 0, 1)])
        self.assertEqual(failures[4:8], [
            ("first", "refill", "wake", 1, 0), ("first", "refill", "between", 0, 2),
            ("reverse", "refill", "between", 0, 2), ("reverse", "refill", "wake", 2, 0)])
        self.assertEqual(len(failures[8:]), 6)
        for _, (_, phase, _, _, arm), issues, late in failures[8:]:
            self.assertEqual(arm, "returning")
            self.assertEqual(issues, ["late admission"])
            self.assertEqual(late, [6, 7, 8] if phase == 20 else [7, 8])

    def test_unpaused_write_count(self):
        count = 0
        for block in (0, 1):
            for row in replay.rows(replay.HERE/f"{block}.jsonl.gz"):
                if row["arm"] != "plain":
                    counts, _ = replay.observed(row, [])
                    self.assertEqual(counts["writes"], counts["established"])
                    count += counts["writes"]
        self.assertEqual(count, 10905)

    def test_lost_write_needs_peer_notification_after_queue(self):
        for change, why in (("local", "peer EOF"), ("early", "unordered clock"),
                            ("missing", "missing notification"), ("state", "CLOSE_WAIT"),
                            ("stamp", "unordered clock"), ("port", "wrong client")):
            row = deepcopy(self.paused[0])
            stream, clock = next((ev, c) for (_, ev), c in zip(row["clients"], row["clocks"], strict=True)
                                 if ev[-1][0] == "lost")
            match change:
                case "local": clock["notification"][2] = True
                case "early": clock["notification"][0] = stream[-2][1] - 1
                case "missing": clock["notification"] = None
                case "state": clock["writes"][-1][-1] = 1
                case "stamp": clock["writes"][-1][1] = stream[-2][1] + 1
                case "port": clock["port"] += 1
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, why):
                replay.observed(row, [], True)

    def test_watcher_and_client_only_cannot_swap(self):
        row = dict(self.paused[0], events=self.paused[1]["events"])
        with self.assertRaisesRegex(ValueError, "ordinary listener"):
            replay.observed(row, [], True)
        row = dict(self.paused[1], events=[])
        with self.assertRaisesRegex(ValueError, "missing admission"):
            replay.observed(row, [], True)

    def test_pause_duration_alone_is_insufficient(self):
        for row in self.paused:
            with self.subTest(arm=row["arm"], wake=row["at_wake"]):
                shifted = dict(row, pause=[1, 300000001])
                with self.assertRaisesRegex(ValueError, "outside observed traffic"):
                    replay.observed(shifted, [], True)
                swapped = dict(row, at_wake=not row["at_wake"])
                with self.assertRaisesRegex(ValueError, "pause placement|outside observed traffic"):
                    replay.observed(swapped, [], True)

    def test_controls_cannot_count_as_ordinary(self):
        with self.assertRaisesRegex(ValueError, "unexpected pause"):
            replay.observed(self.paused[0], [])
        with self.assertRaisesRegex(ValueError, "missing pause"):
            replay.observed(dict(self.paused[0], pause=[0, 299999999]), [], True)
