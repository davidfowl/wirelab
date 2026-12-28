"""Mutations of the single-worker trace. Zero means a successful setting."""
import unittest

from .probe import GET, HEADER, LENGTH, STEP, check


class Settings(unittest.TestCase):
    def test_peer_and_position_matter(self):
        trace = [(1, 0), (1, len(HEADER)), (1, STEP), (2, 0), (2, GET),
                 (1, 0), (1, STEP), (2, GET), (1, 0), (1, LENGTH - 2 * STEP),
                 (1, GET), (1, GET)]
        check(trace, False)
        # Preserve both credit markers and the total number of settings.
        for changed in (trace[:5] + [(2, 0)] + trace[6:],
                        trace[:4] + [(1, 0), (2, GET)] + trace[6:]):
            with self.assertRaisesRegex(ValueError, "settings after credit markers"):
                check(changed, False)
        # An extra setting before any input is deliberately outside the check.
        self.assertEqual(check([(1, 0)] + trace, False)[0:2], [0, 0])

    def test_after_get(self):
        trace = [(1, 0), (1, GET), (1, len(HEADER)), (1, STEP), (2, 0), (2, GET),
                 (1, STEP), (2, GET), (1, LENGTH - 2 * STEP), (1, GET)]
        check(trace, True)
        with self.assertRaisesRegex(ValueError, "settings after GET began"):
            check(trace[:6] + [(1, 0)] + trace[6:], True)
