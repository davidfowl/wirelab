"""Classify only actual pauses between a verified reply and a new attempt."""
from unittest import TestCase

from tests.server.admission.drivers.run import long_pauses, progress


class Timing(TestCase):
    def test_waiter_interval(self):
        waiter = dict(start=500 * progress.MS, received=750 * progress.MS)
        gaps = [(400, 500), (750, 900), (451, 550), (401, 501), (700, 800),
                (450, 600), (650, 750), (200, 950)]
        # An initial 150 ms setup gap and final reply contribute nothing.
        clients = [dict(sends=[0, 150 * progress.MS, b * progress.MS],
                        replies=[0, a * progress.MS, b * progress.MS]) for a, b in gaps]
        self.assertEqual(long_pauses(clients, waiter),
                         dict(before=1, after=1, partial=2, at_least_100ms=3))
