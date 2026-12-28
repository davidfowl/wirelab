"""Guard the sample oracle and rank checks independently of the host."""
import unittest

from . import model


class Election(unittest.TestCase):
    def test_late_tie_has_no_effect_on_a_strict_minimum(self):
        samples = [(1, 100, 20, 3, 1, 2, 4), (1, 100, 20, 3, 1, 2, 1)]
        self.assertEqual(model.lean(samples), ["1 1 4", "1 1 4"])

    def test_unavailable_and_vacant_are_distinct(self):
        samples = [(1, 100, 20, 3, x) for x in (model.NEVER, 0, 80, 81, 101)]
        self.assertEqual(model.lean(samples), ["3 0 1", "vacant", "3 0 2", "3 0 1", "3 0 1"])

    def test_missing_or_extra_owners(self):
        rows = [dict(waiting=2, closed=closed) for closed in ([0, 1], [1, 2], [0], [0, 1, 2])]
        self.assertEqual(model.ranks(rows), [True, False, False, False])

    def test_controls(self):
        model.historical()
