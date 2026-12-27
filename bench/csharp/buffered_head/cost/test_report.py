import unittest

from .report import HERE, budget, load, replay, score


class Replay(unittest.TestCase):
    def setUp(self):
        self.rows = load(HERE, "forward")
        self.stock = self.rows[0]["library"]
        self.direct = self.rows[1]["library"]

    def read(self):
        return replay(self.rows, "forward", self.stock, self.direct)

    def test_rotations(self):
        groups = self.read()
        self.assertEqual(len(groups), 6)
        for slots in groups.values():
            self.assertEqual([len(copy) for copy in slots], [4] * 4)
        self.rows[:2] = self.rows[1::-1]
        with self.assertRaisesRegex(ValueError, "schedule"):
            self.read()

    def test_incomplete(self):
        self.rows.pop()
        with self.assertRaises(ValueError):
            self.read()

    def test_unmatched(self):
        for key, value in (("library", self.stock), ("requests", "32767"), ("shape", "many"),
                           ("jit", "-1"), ("process_ns", "1"), ("wall_ns", "0")):
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.rows = load(HERE, "forward")
                self.rows[1][key] = value
                self.read()

    def test_candidate_in_control(self):
        rows = load(HERE, "control")
        rows[1]["library"] = self.direct
        with self.assertRaisesRegex(ValueError, "assembly"):
            replay(rows, "control", self.stock, self.direct)

    def test_exact_threshold_and_strict_spread(self):
        slots = [[dict(process_ns=ns, allocated=64, jit=0) for _ in range(4)]
                 for ns in (100, 90, 90, 109)]
        self.assertEqual(score(slots)[1:], (True, True, 0))
        for r in slots[3]:
            r["process_ns"] = 110
        self.assertFalse(score(slots)[1])

    def test_tail_cost_can_escape_median_but_allocation_and_jit_cannot(self):
        slots = self.read()["links", False, 32768]
        ns = score(slots)[0]
        largest = max(slots[1], key=lambda r: r["process_ns"])
        largest.update(process_ns=10**12, allocated=1, jit=1)
        self.assertEqual(score(slots), (ns, True, False, 1))

    def test_unequal_work_counts(self):
        lines = ([30, 20, 22, 29], 20)
        self.assertEqual(budget(lines, ([50, 50, 50, 51], 10)), ([300, 200, 1000], False))
        self.assertTrue(budget(lines, ([51, 50, 50, 51], 10))[1])
