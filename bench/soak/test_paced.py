"""Drive steady clients on a simulated clock, without traffic."""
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

    async def test_explicit_start_requires_positive_integer_nanoseconds(self):
        traffic = paced.Paced(0, 0, 200, self.fail)
        with patch.object(run.Traffic, "run_until", side_effect=AssertionError("unexpected traffic")):
            for start in (0, -1, True, 1.5, "10"):
                with self.subTest(start=start), self.assertRaises(ValueError):
                    await traffic.run(1, start_ns=start)

    async def test_early_wake_and_late_start_keep_the_original_cutoff(self):
        # The second wake is just in time for the final sweep. All its
        # turns are already due, so the clock stays fixed during dispatch.
        start = 2 * paced.SECOND
        now = start - 10 * MS
        wakes = iter([start - MS, start + 995 * MS])
        rows, deadlines, sent = [], [], []
        traffic = paced.Paced(0, 0, 200, rows.append)

        async def sleep(seconds):
            nonlocal now
            self.assertEqual(round(seconds * paced.SECOND), start - now)
            now = next(wakes)

        async def background(until):
            deadlines.append((now, until))

        async def exchange(peer, index, n):
            sent.append((index, n, now))
            traffic.small.append(0)

        async def simulated(*args):
            return await lane(*args, clock=lambda: now, sleep=sleep)

        traffic.slow = traffic.stalled = traffic.resets = traffic.burst = background
        traffic.exchange = exchange
        with (patch.object(paced, "monotonic_ns", lambda: now), patch.object(paced.asyncio, "sleep", sleep),
              patch.object(paced, "lane", simulated)):
            await traffic.run(1, start_ns=start)

        ready = start + 995 * MS
        self.assertEqual(deadlines, [(ready, 3)] * (run.SLOW + run.STALLED + run.RESETS + 1))
        self.assertCountEqual(sent, [(index, 9, ready) for index in range(run.STEADY)])
        offers, = rows
        self.assertEqual((offers["start_ns"], offers["ready_ns"]), (start, ready))
        self.assertEqual((offers["checked"], offers["skipped"]), (20, 180))
        self.assertEqual(replay.check(offers)["late"], 180)

    async def test_empty_period_is_recorded_before_reporting_failure(self):
        start = 2 * paced.SECOND
        now = 3 * paced.SECOND

        async def expired(start, rate, index, count, send):
            return await lane(start, rate, index, count, send, clock=lambda: now)

        async def steady_only(traffic, until):
            self.assertEqual(until, 3)
            for _ in range(run.STEADY):
                await traffic.steady(None)

        for requested in (None, start):
            rows = []
            traffic = paced.Paced(0, 0, 200, rows.append)
            clock = [start, now] if requested is None else [now]
            with (self.subTest(start=requested), patch.object(run.Traffic, "run_until", steady_only),
                  patch.object(paced, "lane", expired), patch.object(paced, "monotonic_ns", side_effect=clock)):
                with self.assertRaisesRegex(ValueError, "no checked small GET"):
                    await traffic.run(1, start_ns=requested)
                row, = rows
                self.assertEqual((row["start_ns"], row["ready_ns"]), (start, now))
                self.assertEqual((row["scheduled"], row["skipped"], row["checked"]), (200, 200, 0))
                self.assertIsNone(row["due_to_check_p99_ns"])
                self.assertIsNone(row["start_lag_p99_ns"])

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
