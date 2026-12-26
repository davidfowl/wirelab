"""Exercise probe ordering with the actual Cohort.wave coroutine."""
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import patch

from bench.soak import run
from ..resident.measure import Cohort
from .measure import SLOTS, default_workers
from .replay import HERE, data, verify


class ProbeOrder(IsolatedAsyncioTestCase):
    async def test_probe_never_needs_a_ninth_worker_in_eight_mode(self):
        events = []

        class Driver(Cohort):
            diagnostic = False
            free_before = 0

            async def reserve(self, peer):
                events.append(("grant", peer))

            async def finish(self, peer):
                events.append(("body", peer))

            async def echo(self, peer, wave, index, *, steady):
                events.append(("get", peer))

            def rss(self):
                return 1

        class Observer:
            async def get(self, path, expected):
                events.append((path, expected))

        early, _, _ = default_workers((Driver, 3, 15))
        uploads = list(range(SLOTS))
        for kind, count, free in ((Driver, 8, 0), (early, 7, run.LARGEST)):
            events.clear()
            row = await kind().wave(0, uploads, [], Observer())
            grants = [("grant", peer) for peer in uploads]
            grants.insert(count, (b"/free", str(free).encode()))
            self.assertEqual(events[:9], grants)
            self.assertCountEqual(events[9:17], [("body", peer) for peer in uploads])
            self.assertEqual(events[-1], (b"/free", str(run.BUDGET).encode()))
            self.assertEqual(row.get("probe_grants", SLOTS), count)


class Replay(TestCase):
    def setUp(self):
        self.rows = data(HERE / "eight" / "records")
        self.hashes = [(HERE / name).read_text().strip() for name in ("sha256", "bounded.sha256")]

    def test_keep_failures(self):
        trials = verify(*self.rows, *self.hashes, eight=True)
        self.assertEqual(len(trials), 20)
        self.assertEqual({row["served"] for row in trials}, {324})
        self.assertTrue(any(row["cold_miss"] and not row["over_plan"] for row in trials))
        self.assertTrue(any(row["over_plan"] and not row["cold_miss"] for row in trials))

    def test_separate_schedules(self):
        with self.assertRaisesRegex(ValueError, "process count"):
            verify(*self.rows, *self.hashes)
        with self.assertRaisesRegex(ValueError, "process count"):
            verify(*data(HERE / "matched"), *self.hashes, eight=True)

    def test_changed_probe(self):
        wave = self.rows[2][0]
        for key, value in (("free_before", 0), ("probe_grants", SLOTS), ("grants", 7),
                           ("prefix_ns", 0), ("credit_ns", wave["prefix_ns"]),
                           ("credit_ns", wave["last_grant_ns"]),
                           ("last_grant_ns", wave["elapsed_ns"])):
            with self.subTest(key=key), patch.dict(wave, {key: value}), self.assertRaises(ValueError):
                verify(*self.rows, *self.hashes, eight=True)

    def test_no_time_left_for_gets(self):
        # One long wave can fit the maximum but only 20 of the 60 GETs.
        for wave in self.rows[2][:2]:
            wave["last_grant_ns"] = wave["elapsed_ns"] - 1
        with self.assertRaisesRegex(ValueError, "GET median"):
            verify(*self.rows, *self.hashes, eight=True)

    def test_no_time_left_for_slowest_get(self):
        for wave in self.rows[2][:3]:
            wave["last_grant_ns"] = wave["elapsed_ns"] - 1
        with self.assertRaisesRegex(ValueError, "GET maximum"):
            verify(*self.rows, *self.hashes, eight=True)

    def test_grant_timing_is_only_a_bound(self):
        self.rows[2][0]["last_grant_ns"] += 1
        self.assertEqual(len(verify(*self.rows, *self.hashes, eight=True)), 20)
