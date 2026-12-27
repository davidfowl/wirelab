"""Test gate witnesses, both orders and sensitivity to worker counter edits."""
from copy import deepcopy
from unittest import TestCase

from . import replay, timers


class Active(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.order = replay.cold.load(replay.HERE / "first")

    def test_barrier_control(self):
        row, = replay.cold.records(replay.HERE / "first.jsonl")
        replay.barrier(row, False, replay.PINS)
        with self.assertRaisesRegex(ValueError, "barrier order"):
            replay.barrier(row, True, replay.PINS)
        with self.assertRaisesRegex(ValueError, "barrier digests"):
            replay.barrier(row, False, dict(replay.PINS, hold=replay.PINS["hot"]))
        for n, invalid in ((0, 1), (1, 64), (1, True)):
            altered = deepcopy(row)
            altered["leaders"][n][0] = invalid
            with self.assertRaisesRegex(ValueError, "leaders"):
                replay.barrier(altered, False, replay.PINS)

    def test_timers(self):
        row, = replay.cold.records(replay.HERE / "timers.jsonl")
        digest = replay.PINS["hold"]
        timers.check(row, digest)
        with self.assertRaisesRegex(ValueError, "timer binary"):
            timers.check(row, replay.PINS["hot"])
        missing = deepcopy(row)
        missing["before_second"][0] = 0
        with self.assertRaisesRegex(ValueError, "expiry before restart"):
            timers.check(missing, digest)
        for w in range(timers.N):
            for event in ([500, 1], [500, 0], [-1, 1]):
                altered = deepcopy(row)
                waits = altered["waits"][w]
                expiry = waits.index([500, 0])
                waits[expiry + (event == [500, 0])] = event
                with self.assertRaises(ValueError):
                    timers.check(altered, digest)

    def test_untimed_blind_spot(self):
        # A sequence of completed polls doesn't locate the winning
        # barrier worker. Exchange valid leaders with no other edit.
        row, = replay.cold.records(replay.HERE / "timers.jsonl")
        row["leaders"][0] = (row["leaders"][0] + 1) % timers.N
        timers.check(row, replay.PINS["hold"])

    def test_orders(self):
        for reverse, name in enumerate(("first", "review")):
            order = replay.cold.load(replay.HERE / name)
            rows = replay.trials(order, replay.PINS, reverse)
            self.assertEqual(len(rows), 8)
            with self.assertRaisesRegex(ValueError, "trial order"):
                replay.trials(order, replay.PINS, not reverse)
            with self.assertRaisesRegex(ValueError, "wrong builds"):
                replay.trials(order, dict(replay.PINS, hot="0" * 64), reverse)

    def test_reader_history(self):
        order = deepcopy(self.order)
        previous, later = order[2][:2]
        i = next(i for i, row in enumerate(previous["tasks"]) if row[0])
        later["tasks"][i][0] = 0
        with self.assertRaisesRegex(ValueError, "task counter regression"):
            replay.trials(order, replay.PINS, False)

    def test_credit_and_progress(self):
        for key, value in (("prefix_bytes", 7), ("free_during", 1), ("free", 0),
                           ("driver_ns", 0), ("steady_min", 0), ("threads", 65), ("errors", 1)):
            order = deepcopy(self.order)
            next(r for r in order[1] if r["work"] == "partial")[key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                replay.trials(order, replay.PINS, False)

    def test_peak(self):
        order = deepcopy(self.order)
        order[0][0]["over_peak"] ^= 1
        with self.assertRaisesRegex(ValueError, "lost sampled excess"):
            replay.trials(order, replay.PINS, False)

    def test_activity_is_not_authenticated(self):
        # Preserve every period total. A single byte reassigned from a
        # repeat reader to a new slot still changes the activity counts.
        order = deepcopy(self.order)
        old = replay.trials(order, replay.PINS, False)
        previous, final = [cut for cut in order[2]
                           if cut["work"] == "tiny" and cut["build"] == "hot"][-2:]
        before = list(replay.quiet.points(order[2]))
        pairs = list(zip(previous["tasks"], final["tasks"], strict=True))
        donor = next(b for a, b in pairs if 0 < a[0] < b[0] - 1)
        unused = next(b for _, b in pairs if b[0] == 0)
        donor[0] -= 1
        unused[0] += 1
        self.assertEqual(before, list(replay.quiet.points(order[2])))
        new = replay.trials(order, replay.PINS, False)
        self.assertEqual(sum(sum(r["first_reads"]) for r in new),
                         1 + sum(sum(r["first_reads"]) for r in old))

    def test_middle_sample(self):
        # First fixed candidate finishes below 110% of 2484 KiB.
        # Raising only the middle quiet sample by 156 KiB crosses
        # that limit without approaching the recorded active peak.
        order = deepcopy(self.order)
        rows = [r for r in order[1] if r["work"] == "fixed" and r["build"] == "hot"]
        self.assertEqual([r["quiet_kib"] for r in rows], [2484, 2580, 2664])
        rows[1]["quiet_kib"] += 156
        order[2][4]["quiet_kib"] += 156
        with self.assertRaisesRegex(ValueError, "missing driver miss"):
            replay.trials(order, replay.PINS, False)

    def test_reverse_fixed_growth(self):
        order = replay.cold.load(replay.HERE / "review")
        rows = order[2][:3]
        self.assertTrue(all((r["work"], r["build"]) == ("fixed", "hot") for r in rows))
        self.assertEqual([r["quiet_kib"] for r in rows], [2364, 2588, 2648])
        nh = [r["groups"]["nh"] for r in rows]
        self.assertEqual([g["Size"] for g in nh], [547684, 547708, 545672])
        self.assertEqual([g["regions"] for g in nh], [8, 8, 7])
        for key in ("Rss", "Private_Dirty", "Anonymous"):
            self.assertEqual([g[key] for g in nh], [1336, 1560, 1620])
        other = [{k: v for k, v in r["groups"].items() if k != "nh"} for r in rows]
        self.assertEqual(other, [other[0]] * 3)
        self.assertTrue(all(g["Swap"] == g["AnonHugePages"] == 0
                            for r in rows for g in r["groups"].values()))
        pairs = list(zip(rows[0]["tasks"], rows[-1]["tasks"], strict=True))
        self.assertEqual(sum(b[1] - a[1] for a, b in pairs if a[0] == 0 < b[0]), 2295)
        self.assertEqual(sum(b[1] - a[1] for a, b in pairs if 0 < a[0] < b[0]), 12998)
        self.assertEqual(sum(b[1] - a[1] for a, b in pairs if a[0] == b[0]), 0)
        self.assertEqual(sum(b[2] - a[2] for a, b in pairs), 0)
        result = replay.trials(order, replay.PINS, True)[0]
        self.assertEqual((result["needed"], result["residual"]), (48, 48))
        order[0][0]["misses"] = 0
        with self.assertRaisesRegex(ValueError, "missing driver miss"):
            replay.trials(order, replay.PINS, True)

    def test_mixed_miss_without_new_readers(self):
        order = replay.cold.load(replay.HERE / "review")
        result = replay.trials(order, replay.PINS, True)[6]
        self.assertEqual((result["work"], result["build"]), ("mixed", "hot"))
        self.assertEqual(result["first_reads"], [53, 0])
        self.assertEqual((result["nh_delta"], result["needed"], result["residual"]),
                         (-1224, 330, 0))
        order[0][6]["misses"] = 0
        with self.assertRaisesRegex(ValueError, "missing driver miss"):
            replay.trials(order, replay.PINS, True)
