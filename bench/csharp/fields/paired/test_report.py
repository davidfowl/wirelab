from contextlib import redirect_stdout
from io import StringIO
from unittest import TestCase

from .report import HERE, builds, evaluate, load, split


class Paired(TestCase):
    def test_slow_copies(self):
        def decision(values):
            return evaluate([[dict(process_ns=x, allocated=8, jit=0) for _ in range(4)]
                             for x in values])[1:3]

        self.assertEqual(decision((100, 90, 90, 109)), (True, False))
        self.assertEqual(decision((100, 90, 90, 110)), (False, False))
        self.assertEqual(decision((100, 112, 111, 110)), (False, True))
        # A single slow copy escapes the two-copy regression condition.
        self.assertEqual(decision((100, 112, 110, 110)), (False, False))

    def test_compilation_or_more_allocation_blocks_cpu_pass(self):
        slots = [[dict(process_ns=x, allocated=8, jit=0) for _ in range(4)]
                 for x in (100, 50, 50, 100)]
        self.assertTrue(evaluate(slots)[1])
        slots[0][0]["jit"] = 1
        self.assertFalse(evaluate(slots)[1])
        slots[0][0]["jit"] = 0
        slots[2][1]["allocated"] += 1
        self.assertFalse(evaluate(slots)[1])

    def test_changed_identity_or_suspension(self):
        ids = builds(HERE)
        for key, value in (("library", ids["stock"]), ("check", "0" * 64), ("arm", "stock"),
                           ("suspensions", "0"), ("allocated_bytes", "1000000000")):
            rows = load(HERE / "split.jsonl")
            target = rows[1] if key in rows[1] else rows[1]["rows"][2]
            target[key] = value
            with self.subTest(key=key), redirect_stdout(StringIO()), self.assertRaises(ValueError):
                split(rows, ids)

    def test_earlier_candidate_cannot_replace_combined(self):
        ids = builds(HERE)
        previous = builds(HERE.parent / "neighbor")
        with redirect_stdout(StringIO()), self.assertRaisesRegex(ValueError, "split assembly"):
            split(load(HERE / "split.jsonl"), {**ids, "neighbor": previous["neighbor"]})
