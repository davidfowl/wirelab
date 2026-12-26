"""Exercise probe ordering with the actual Cohort.wave coroutine."""
from unittest import IsolatedAsyncioTestCase

from bench.soak import run
from ..resident.measure import Cohort
from .measure import SLOTS, default_workers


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
