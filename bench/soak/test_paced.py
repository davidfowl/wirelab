"""Drive a single steady client on a simulated clock, without traffic."""
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch

from . import paced, run
from .paced import lane
from .origin import replay

MS = 1_000_000


class Paced(IsolatedAsyncioTestCase):
    async def simulate(self, durations, *, start=0, now=0, index=0, first_error=None):
        calls = []

        async def sleep(seconds):
            nonlocal now
            now += round(seconds * 1_000_000_000)

        async def send(n):
            nonlocal now
            calls.append((n, now))
            now += durations[n] * MS
            if n == 0 and first_error:
                raise first_error

        row = await lane(start, 200, index, len(durations), send, clock=lambda: now, sleep=sleep)
        self.assertEqual(row["scheduled"], len(durations))
        self.assertEqual(row["attempted"], len(calls))
        self.assertEqual(row["attempted"], row["checked"] + row["refused"] + row["failed"])
        self.assertEqual(row["scheduled"], row["attempted"] + row["skipped"] + row["unattempted"])
        return calls, row

    async def test_lane_offset_from_shared_start(self):
        calls, row = await self.simulate([1, 2], start=10 * MS, index=1)
        self.assertEqual(calls, [(0, 15 * MS), (1, 115 * MS)])
        self.assertEqual(row["lag_ns"], [0, 0])
        self.assertEqual(row["due_ns"], [MS, 2 * MS])
        self.assertEqual(row["turns"], [[1, "checked", 5 * MS, 6 * MS],
                                        [21, "checked", 105 * MS, 107 * MS]])

    async def test_late_slot_keeps_its_original_due_time(self):
        calls, row = await self.simulate([199, 50, 50])
        self.assertEqual(calls, [(0, 0), (1, 199 * MS), (2, 249 * MS)])
        self.assertEqual(row["checked"], 3)
        self.assertEqual(row["lag_ns"], [0, 99 * MS, 49 * MS])
        self.assertEqual(row["due_ns"], [199 * MS, 149 * MS, 99 * MS])

    async def test_next_deadline_skips_expired_slot(self):
        calls, row = await self.simulate([200, 50, 50])
        self.assertEqual(calls, [(0, 0), (2, 200 * MS)])
        self.assertEqual((row["checked"], row["skipped"]), (2, 1))
        self.assertEqual(row["turns"][1], [20, "skipped", 200 * MS, None])
        self.assertEqual(row["lag_ns"], [0, 0])
        self.assertEqual(row["due_ns"], [200 * MS, 50 * MS])

    async def test_all_skipped_has_no_timing_samples(self):
        calls, row = await self.simulate([1, 2, 3], now=300 * MS)
        self.assertEqual(calls, [])
        self.assertEqual(row["skipped"], 3)
        self.assertEqual((row["lag_ns"], row["due_ns"]), ([], []))
        report = paced.summarize([row] * 20, 3)
        self.assertEqual(report["skipped"], 60)
        self.assertIsNone(report["start_lag_p99_ns"])
        self.assertIsNone(report["due_to_check_p99_ns"])

    async def test_final_offset_does_not_extend_period(self):
        calls, row = await self.simulate([1], index=19, now=100 * MS)
        self.assertEqual(calls, [])
        self.assertEqual(row["skipped"], 1)

    async def test_refusal_leaves_next_slot_available(self):
        calls, row = await self.simulate([2, 3], first_error=run.Refused)
        self.assertEqual(calls, [(0, 0), (1, 100 * MS)])
        self.assertEqual((row["refused"], row["checked"]), (1, 1))
        self.assertEqual(row["lag_ns"], [0, 0])
        self.assertEqual(row["due_ns"], [3 * MS])
        self.assertEqual(row["turns"][0], [0, "refused", 0, 2 * MS])

    async def test_failure_leaves_future_slots_unattempted(self):
        calls, row = await self.simulate([1, 2, 3], first_error=OSError)
        self.assertEqual(calls, [(0, 0)])
        self.assertEqual((row["failed"], row["unattempted"]), (1, 2))
        self.assertEqual(row["lag_ns"], [0])
        self.assertEqual(row["due_ns"], [])
        self.assertEqual(row["turns"], [[0, "failed", 0, MS],
                                        [20, "unattempted", None, None],
                                        [40, "unattempted", None, None]])

    async def test_empty_period_is_recorded_before_reporting_failure(self):
        rows = []
        traffic = paced.Paced(0, 0, 200, rows.append)

        async def expired(start, rate, index, count, send):
            return await lane(start, rate, index, count, send, clock=lambda: start + paced.SECOND)

        async def steady_only(traffic, seconds):
            for _ in range(run.STEADY):
                await traffic.steady(None)

        with patch.object(run.Traffic, "run", steady_only), patch.object(paced, "lane", expired):
            with self.assertRaisesRegex(ValueError, "no checked small GET"):
                await traffic.run(1)
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]["scheduled"], rows[0]["skipped"], rows[0]["checked"]), (200, 200, 0))
        self.assertIsNone(rows[0]["due_to_check_p99_ns"])
        self.assertIsNone(rows[0]["start_lag_p99_ns"])

    async def test_replay_a_driver_window_without_sockets(self):
        rows = []
        for index in range(20):
            durations = [1] * 300
            if index == 0:
                durations[0] = 300  # two expired slots
            _, row = await self.simulate(durations, now=200 * MS if index == 1 else 0, index=index)
            rows.append(row)
        offers = dict(period=0, rate=200, seconds=30, **paced.summarize(rows, 300))
        self.assertEqual(offers["checked"], 5997)
        self.assertEqual(replay.check(offers), dict(busy=2, late=1, slowest_get_ns=300 * MS))

    async def test_omitted_lane_and_missing_offers_are_rejected(self):
        _, row = await self.simulate([200, 50, 50])
        with self.assertRaises(ValueError):
            paced.summarize([row] * (run.STEADY - 1), 3)
        with self.assertRaises(ValueError):
            paced.summarize([dict(row, skipped=0)] * run.STEADY, 3)
