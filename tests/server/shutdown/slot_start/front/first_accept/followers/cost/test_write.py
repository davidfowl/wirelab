"""Test strict wins per launch before reducing to a process median."""
from unittest import TestCase

from .write import HERE, block, gaps, replay


class Write(TestCase):
    def test_original_blocks(self):
        for name, expected in (
                ("first", [(0,2,0,0,3,3,3), (1,1,1,1,1,2,2), (2,2,2,2,2,2,2), (0,0,0,0,0,0,3)]),
                ("review", [(1,1,1,1,1,2,2), (1,4,3,4,4,4,5), (1,1,1,1,1,2,2), (0,1,1,1,1,2,4)])):
            results = replay(HERE.parent / (name + ".jsonl"), compare=block)
            self.assertEqual([results[k] for k in sorted(results)], expected)

    def test_caps_never_add_time(self):
        t = dict(accepted=10, session=30, front=40, write=65, reply=70)
        self.assertEqual(gaps(t, 40, 80), (0, 10, 25, 0, 35, 0, 55))
        self.assertEqual(gaps(t, 5, 25), (0, 10, 25, 30, 35, 30, 55))
        with self.assertRaises(ValueError):
            gaps(dict(t, front=70), 5, 25)

    def test_only_combined_can_cross(self):
        # The cutoff is 80. Removing either 10 or 20 alone cannot
        # move a receipt at 100 below the cutoff. Saving 21 can.
        controls = [[dict(reply=n, accepted=10, session=20, write=29)] * 25 for n in (90, 100)]
        t = dict(accepted=10, session=30, front=40, write=60, reply=100, receive=79)
        candidate = [(t, None)] * 12 + [(dict(t, receive=80), None)] * 13
        self.assertFalse(any(block(candidate, controls, [])))
        candidate[12] = t, None
        self.assertEqual(block(candidate, controls, []), [False, False, False, True, True, True, True])
        # Changing the write continuation alone cannot change these decisions.
        candidate[12] = dict(t, written=130), None
        self.assertTrue(block(candidate, controls, [])[3])
