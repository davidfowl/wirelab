"""Replay one synthetic 30-second window at 200 offers per second."""
from unittest import TestCase

from . import replay
from .test_demand import offers

MS = 1_000_000


def window(refusals=False):
    row = offers(80 if refusals else 0)
    row.update(start_lag_p99_ns=(2 if refusals else 1) * MS, due_to_check_p99_ns=10 * MS)
    for index, lane in enumerate(row["lanes"]):
        lane["turns"] = []
        for n in range(300):
            ordinal = 20 * n + index
            due = ordinal * 5 * MS
            # Four refusals per lane, all on upload slots in period zero.
            if refusals and n < 80 and (index + n) % 20 == 17:
                turn = [ordinal, "refused", due + 2 * MS, due + 90 * MS]
            else:
                turn = [ordinal, "checked", due + MS, due + 10 * MS]
            lane["turns"].append(turn)
    return row


class Replay(TestCase):
    def test_scheduled_start_and_readiness_bound_every_lane(self):
        old = window()
        start = 2 * replay.SECOND
        with self.assertRaises(ValueError):
            replay.check(old, start_ns=start)
        row = dict(old, start_ns=start, ready_ns=start + MS)
        self.assertEqual(replay.check(row, start_ns=start), replay.check(old))
        with self.assertRaises(ValueError):
            replay.check(row, start_ns=start + 1)
        for changes in (dict(ready_ns=start - 1), dict(ready_ns=start + MS + 1),
                        dict(ready_ns=None), dict(start_ns=False), dict(start_ns=0)):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                replay.check(dict(row, **changes))

    def test_recompute_both_percentiles(self):
        row = window()
        # Exactly the slowest 60 of 6,000 fall above the nearest rank.
        for turn in row["lanes"][0]["turns"][:60]:
            turn[3] += MS
        self.assertEqual(replay.check(row), dict(busy=0, late=0, slowest_get_ns=10 * MS))
        for key in ("start_lag_p99_ns", "due_to_check_p99_ns"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                replay.check(dict(row, **{key: row[key] + 1}))

    def test_refusals_contribute_lag_but_no_checked_latency(self):
        row = window(refusals=True)
        self.assertEqual(replay.check(row), dict(busy=0, late=0, slowest_get_ns=9 * MS))
        with self.assertRaises(ValueError):
            replay.check(dict(row, due_to_check_p99_ns=90 * MS))
        # Rotate the workload so those same refusals now fall on GETs.
        with self.assertRaises(ValueError):
            replay.check(dict(row, period=3))

    def test_busy_until_expiry_then_late(self):
        row = window()
        lane = row["lanes"][0]
        for counts in (row, lane):
            counts["attempted"] -= 2
            counts["checked"] -= 2
            counts["skipped"] = 2
        turns = lane["turns"]
        turns[0][3] = 200 * MS
        turns[1] = [20, "skipped", 200 * MS, None]
        turns[2] = [40, "skipped", 300 * MS, None]
        self.assertEqual(replay.check(row), dict(busy=1, late=1, slowest_get_ns=199 * MS))
        turns[2][2] -= 1
        with self.assertRaises(ValueError):
            replay.check(row)

    def test_only_failure_can_end_a_lane_early(self):
        row = window()
        lane = row["lanes"][0]
        for counts in (row, lane):
            counts["attempted"] -= 1
            counts["checked"] -= 2
            counts.update(failed=1, unattempted=1)
        turns = lane["turns"]
        turns[-2][1] = "failed"
        turns[-1][1:] = ["unattempted", None, None]
        self.assertEqual(replay.check(row), dict(busy=0, late=0, slowest_get_ns=9 * MS))
        turns[-2][1:] = ["unattempted", None, None]
        turns[-1][1:] = ["failed", 29_901 * MS, 29_910 * MS]
        with self.assertRaises(ValueError):
            replay.check(row)

    def test_turns_must_match_the_schedule(self):
        for defect in ("missing", "reordered", "early", "overlap", "wrong outcome"):
            with self.subTest(defect=defect), self.assertRaises(ValueError):
                row = window()
                turns = row["lanes"][1]["turns"]
                if defect == "missing":
                    turns.pop()
                elif defect == "reordered":
                    turns.reverse()
                elif defect == "early":
                    turns[0][2] = 5 * MS - 1
                elif defect == "overlap":
                    turns[0][3] = turns[1][2] + 1
                else:
                    turns[0][1] = "failed"
                replay.check(row)
