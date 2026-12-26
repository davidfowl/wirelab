"""Do not shift the reader, acceptance or a yield on another socket."""
from unittest import TestCase

from .session import HERE, block, replay, shifts


class Session(TestCase):
    def test_observed(self):
        for name, expected in (
                ("first", [(0,2,2,2,2), (1,1,1,1,1), (2,2,2,2,2), (0,0,0,0,0)]),
                ("review", [(1,1,1,1,1), (1,4,4,4,4), (1,1,1,1,1), (0,1,1,1,1)])):
            results = replay(HERE.parent / (name + ".jsonl"))
            self.assertEqual([results[k] for k in sorted(results)], expected)

    def test_no_expansion(self):
        t = dict(accepted=20, session=40, to_session=20, reply=50)
        self.assertEqual(shifts(t, 2, 5, 21), (0, 2, 0, 15, 20))
        with self.assertRaisesRegex(ValueError, "gap"):
            shifts(t, 21, 5, 20)

    def test_reader_and_front_slot(self):
        t = dict(accepted=20, session=40, to_session=20, reply=50, receive=-1)
        other = [1, 1, 0, 0, 0, 0, 20]
        first = [0, 1, 2, 3, 1, 17, 20]
        controls = [[dict(reply=40, to_session=gap)] * 25 for gap in (5, 12)]
        cases = [(t, first)] * 12 + [(t, other)] * 13
        self.assertEqual(block(cases, controls, []), [False, False, False, True, True])
        cases[12] = t, first
        self.assertTrue(block(cases, controls, [])[1])
        t["receive"] = 40
        self.assertFalse(any(block(cases, controls, [])))
