"""Keep the amount of work, worker ownership and credit projections falsifiable."""
import unittest

from . import replay


class Interval(unittest.TestCase):
    def setUp(self):
        self.series = replay.data(replay.HERE / "first")
        self.attempts, self.rows, self.events = self.series
        self.pins = replay.digest_pins()

    def check(self):
        return replay.verify(*self.series, self.pins)

    def test_records(self):
        self.assertEqual([r["served"] for r in self.check()], [324] * 6)
        with self.assertRaisesRegex(ValueError, "start order"):
            replay.verify(*self.series, self.pins, reverse=True)
        self.attempts[1]["sha256"] = self.pins["interval"]
        with self.assertRaisesRegex(ValueError, "wrong executable"):
            self.check()

    def test_bridge(self):
        self.events[0]["free_4"] = 7 * replay.run.LARGEST
        with self.assertRaisesRegex(ValueError, "credit sequence"):
            self.check()

    def test_ordinary_sentinel(self):
        self.events[0]["batch_last_0"] = 0
        with self.assertRaisesRegex(ValueError, "ordinary counters"):
            self.check()

    def test_restoration_vs_limit(self):
        batch = self.events[18:21]
        for build in ("carry", "interval"):
            cases = []
            calls = list(replay.steps(batch, build, cases))
            self.assertEqual(calls, [(0, 0), (0, 0), (0, 1)] if build == "carry"
                             else [(0, 0), (1, 0), (1, 1)])
            self.assertEqual(len(cases), 48)
            self.assertEqual([j for j, (_, result) in enumerate(cases) if result.endswith(" 1")],
                             [47] if build == "carry" else [23, 40, 47])

    def test_wrong_worker_preserves_total(self):
        row = self.events[19]
        key = "batch_released_"
        winner = next(i for i in range(8) if row[key + str(i)])
        idle = next(i for i in range(8) if
                    row[f"batch_refunded_{i}"] == self.events[18][f"refunded_{i}"])
        row[key + str(winner)] -= 1
        row[key + str(idle)] += 1
        with self.assertRaisesRegex(ValueError, "wrong cleanup worker"):
            self.check()

    def test_late_call_preserves_final_total(self):
        row = self.events[19]
        for i in range(8):
            row[f"batch_released_{i}"] = 0
        with self.assertRaisesRegex(ValueError, "wrong cleanup count"):
            self.check()

    def test_quiet_growth_failure_preserved(self):
        failed = next(a for a in self.attempts if a["misses"] > 0)
        failed["misses"] = 0
        with self.assertRaisesRegex(ValueError, "missing driver miss"):
            self.check()

    def test_clock_limit(self):
        row = self.events[18]
        row["pair_ns"] += 1
        self.check()  # Interior timestamps cannot be reconstructed.
        row["pair_ns"] = row["batch_ns"]
        with self.assertRaisesRegex(ValueError, "probe order"):
            self.check()


class Boundary(unittest.TestCase):
    def test_batched_observations_hide_shifted_calls(self):
        from .boundary import expected

        # Counts can agree in each concurrent batch while the native
        # update selects a different refund. No worker order is recorded.
        def observed(calls):
            return [sum(first <= n <= first + 5 for n in calls) for first in (1, 8, 15)]

        policy = [8, 16]
        self.assertEqual(observed(policy), [0, 1, 1])
        for shifted in ([9, 18], [8, 15]):
            self.assertEqual(observed(policy), observed(shifted))
        self.assertEqual(expected("interval", 7, 1, False)[-1], 0)
        self.assertEqual(expected("interval", 8, 1, False)[-1], 1)
        self.assertEqual(expected("carry", 8, 1, False)[-1], 0)
        for mode in ("carry", "interval"):
            self.assertEqual(expected(mode, 8, 2, True)[-1], 1)

    def test_serial_records(self):
        from .boundary import expected

        lines = (replay.HERE / "boundary.txt").read_text().splitlines()
        for mode in ("carry", "interval"):
            pin = replay.digest_pins()[mode]
            self.assertEqual(lines.count("Rattle soak SHA-256 " + pin), 2)
            observations = [tuple(map(int, line.split()[1:])) for line in lines if line.startswith(mode + " ")]
            sequence = [(i, 0) for i in range(4)] + [(i, 1) for i in range(3, 9)] + [(8, 2)]
            for (full, tiny), row in zip(sequence, observations, strict=True):
                restored = tiny == 2
                self.assertEqual(row[0], replay.run.BUDGET if restored else replay.run.BUDGET - replay.run.LARGEST)
                self.assertEqual(row[1:], expected(mode, full, tiny, restored))
        self.assertEqual(sum(line.endswith("graceful stop passed") for line in lines), 2)


class Listener(unittest.TestCase):
    def test_new_listener_separate_from_old_builds(self):
        from . import listener

        pin = (replay.HERE / "listener.sha256").read_text().strip()
        folder = replay.HERE / "current"
        results = listener.verify(folder, pin)
        self.assertEqual([r["served"] for r in results], [324, 324])
        self.assertEqual([(r["cold_miss"], r["over_plan"]) for r in results], [(1, 1), (0, 0)])
        with self.assertRaisesRegex(ValueError, "wrong executable"):
            listener.verify(folder, replay.digest_pins()["baseline"])
        with self.assertRaisesRegex(ValueError, "incomplete series"):
            replay.verify(*replay.data(folder), replay.digest_pins())
        review = replay.HERE / "current-review"
        with self.assertRaisesRegex(ValueError, "start order"):
            listener.verify(review, pin)
        reverse = listener.verify(review, pin, reverse=True)
        self.assertEqual([(r["cold_miss"], r["over_plan"]) for r in reverse], [(1, 0), (1, 0)])
