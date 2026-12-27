"""Bounds on the observed counters, including a stronger rule the retry violates."""
from copy import deepcopy
from unittest import TestCase

from . import capture, guard, replay


class Returns(TestCase):
    def test_reply(self):
        data = b"two 1 1 1 0 1 1 0"
        self.assertEqual(capture.decode(data, "two", 1), [[1, 1, 1, 0, 1, 1, 0]])
        for bad in (data[:-2], data + b" 0", data.replace(b"two", b"one"), data + b"x"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                capture.decode(bad, "two", 1)

    def test_decision_bounds(self):
        for bad in ([0, 1, 0, 0, 0, 0, 0], [1, 1, 1, 1, 0, 0, 0],
                    [1, 0, 1, 0, 0, 0, 0], [1, 1, 0, 0, 1, 0, 0],
                    [1, 1, 1, 0, 0, 1, 0], [1, 1, 1, 0, 1, 0, 1],
                    [True, 0, 0, 0, 0, 0, 0], [2**64, 0, 0, 0, 0, 0, 0]):
            with self.subTest(row=bad), self.assertRaises(ValueError):
                replay.counters(bad, [0] * 7, "two")

    def test_pending_and_skips(self):
        for allowed in ([1, 0, 0, 1, 0, 0, 0], [1, 1, 0, 0, 0, 0, 0],
                        [1, 1, 1, 0, 1, 0, 0], [1, 1, 1, 0, 0, 0, 1]):
            replay.counters(allowed, [0] * 7, "two")

    def test_no_reset(self):
        with self.assertRaisesRegex(ValueError, "regression"):
            replay.counters([1, 1, 0, 0, 0, 0, 0], [1, 1, 1, 0, 0, 0, 0], "two")

    def test_old_rule(self):
        twice = [1, 1, 1, 0, 1, 1, 0]
        replay.counters(twice, [0] * 7, "two")
        with self.assertRaisesRegex(ValueError, "second pass"):
            replay.counters(twice, [0] * 7, "one")

    def test_guest_is_not_a_request(self):
        row, = replay.cold.records(replay.HERE / "extra_visit.jsonl")
        self.assertEqual(row["sha256"], replay.DIAGNOSTIC)
        self.assertEqual(row["workers"], [[3, 0, 0, 1, 0, 0, 0]])
        self.assertFalse(guard.original(row["workers"], "one", 1))
        guard.check(row["workers"], "one", 1)

    def test_last_worker(self):
        # One worker granting itself cleanup passes the numerical bounds.
        bad = [2, 1, 1, 0, 0, 0, 0]
        replay.counters(bad, [0] * 7, "one")
        with self.assertRaisesRegex(ValueError, "guard"):
            guard.check([bad], "one", 1)

    def test_spare(self):
        both = [[1, 1, 1, 0, 1, 1, 0], [1, 0, 0, 0, 0, 0, 0]]
        guard.check(both, "two", 2)
        for i in (0, 1):
            bad = deepcopy(both)
            bad[0][4:6] = [0, 0]
            if i:
                bad[1][4:6] = [1, 1]
            with self.assertRaises(ValueError):
                guard.check(bad, "two", 2)

    def test_snapshots(self):
        cuts = [dict(work="fixed", period=i, build="two") for i in range(2)]
        records = [dict(cut, workers=[[50*n, n, n, 0, n, n, 0]] + [[0] * 7] * 63)
                   for n, cut in enumerate(cuts, 1)]
        self.assertEqual([r["progress"] for r in replay.snapshots(records, cuts, "two")], [(1, 1, 1)] * 2)
        short = deepcopy(records)
        short[0]["workers"][0][0] = 39
        with self.assertRaisesRegex(ValueError, "fewer visits"):
            list(replay.snapshots(short, cuts, "two"))
        for changed in (records[1:], records[::-1], records[:1]):
            with self.assertRaises(ValueError):
                list(replay.snapshots(changed, cuts, "two"))
        for row in records:
            row["workers"].reverse()
        # A consistent permutation still passes. No OS task identity.
        self.assertEqual([r["progress"] for r in replay.snapshots(records, cuts, "two")], [(1, 1, 1)] * 2)
        records[1]["workers"][-1][4:6] = [1, 1]
        with self.assertRaisesRegex(ValueError, "no completed follow-up"):
            list(replay.snapshots(records, cuts, "two"))

    def test_middle_miss(self):
        block = replay.cold.load(replay.HERE / "first" / "one")
        cuts = block[2][3:6]
        self.assertEqual([r["quiet_kib"] for r in cuts], [2636, 4960, 4864])
        self.assertEqual([replay.cold.deficit(*gap) for gap in replay.cold.gaps(cuts)],
                         [(2061, 13), (1965, 0)])
        attempts, rows, _ = block
        attempts[1]["misses"] = 0
        with self.assertRaisesRegex(ValueError, "missing driver miss"):
            replay.cold.bursts(attempts, rows, order=("ordinary", "one"), work_plan=replay.cold.PLAN)

    def test_peak(self):
        attempts, rows, _ = replay.cold.load(replay.HERE / "first" / "one")
        self.assertEqual(rows[-1]["high_kib"], 79084)
        self.assertEqual(rows[-1]["ceiling_kib"], 67252)
        attempts[-1]["over_peak"] = 0
        with self.assertRaisesRegex(ValueError, "lost sampled excess"):
            replay.cold.bursts(attempts, rows, order=("ordinary", "one"), work_plan=replay.cold.PLAN)

    def test_rejected_order(self):
        attempts, rows, _ = replay.cold.load(replay.HERE / "review" / "one")
        self.assertEqual([(r["build"], r["period"], r["errors"]) for r in rows if r["errors"]],
                         [("ordinary", 0, 1), ("ordinary", 1, 1)])
        self.assertEqual((attempts[-1]["work"], attempts[-1]["misses"]), ("mixed", 3))
        with self.assertRaisesRegex(ValueError, "progress or errors"):
            replay.cold.bursts(attempts, rows, order=("one", "ordinary"), work_plan=replay.cold.PLAN)

    def test_actual_guard(self):
        rows = replay.cold.records(replay.HERE / "guard.jsonl")
        matches = []
        for row, (mode, n) in zip(rows, guard.CASES, strict=True):
            guard.check(row["workers"], mode, n)
            matches.append(guard.original(row["workers"], mode, n))
        self.assertEqual(matches, [False, False, False, True])

    def test_retry_misses(self):
        for order, series, peak, gap in ((("ordinary", "two"), "first", 62116, 5267),
                                         (("two", "ordinary"), "review", 76344, 5776)):
            attempts, rows, cuts = replay.cold.load(replay.HERE / series / "two")
            results = replay.cold.bursts(attempts, rows, order=order, work_plan=replay.cold.PLAN)
            mixed, = [r for r in results if (r["work"], r["build"]) == ("mixed", "two")]
            pair = [r for r in cuts if (r["work"], r["build"]) == ("mixed", "two")]
            self.assertEqual(mixed["high"], peak)
            self.assertEqual(mixed["over"], int(series == "review"))
            self.assertEqual(replay.cold.deficit(*next(replay.cold.gaps(pair))), (gap, 0))

    def test_archived_returns(self):
        for mode, names, expected in (("one", ("first", "review", "repeat"), (1300, 1300, 0, 0)),
                                      ("two", ("first", "review"), (881, 881, 854, 583))):
            records = []
            for name in names:
                folder = replay.HERE / name
                points = replay.cold.records(folder / f"{mode}.jsonl")
                cuts = replay.cold.load(folder / mode)[2]
                records.extend(replay.snapshots(points, cuts, mode))
            active, first, second = map(sum, zip(*(r["progress"] for r in records), strict=True))
            visits = [p for r in records for p in r["workers"]]
            excess = sum(p[2] + p[5] > p[0] for p in visits)
            self.assertEqual((active, first, second, excess), expected)
            self.assertFalse(any(p[3] or p[6] for p in visits))
