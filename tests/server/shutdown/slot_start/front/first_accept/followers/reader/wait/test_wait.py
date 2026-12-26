"""Challenge the signal order independently of any listener timing."""
from io import BytesIO, StringIO
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock

from .capture import Gate, release
from .replay import bracket


class WaitTest(TestCase):
    def test_ignore_running_and_unrelated_sleep(self):
        stat = Mock()
        stat.read_bytes.side_effect = [b"123 (name) R 0", b"123 (name) S 0", b"123 (name) S 0"]
        stat.with_name.return_value.open.side_effect = [BytesIO(b"4  "), BytesIO(b"45 ")]
        pipe = StringIO()
        before, after, number = release(Mock(), stat, pipe)
        self.assertLessEqual(before, after)
        self.assertEqual(stat.read_bytes.call_count, 3)
        self.assertEqual(number, 45)
        self.assertEqual(pipe.getvalue(), "armed\n")

    def test_error_unblocks_without_success(self):
        pipe = StringIO()
        with self.assertRaises(TimeoutError):
            release(SimpleNamespace(wait=lambda _: False), None, pipe)
        self.assertEqual(pipe.getvalue(), "armed\n")

    def test_no_early_done_or_double_arm(self):
        pipe = StringIO()
        gate = Gate(Mock(), pipe)
        with self.assertRaises(ValueError):
            gate.write("done\n")
        gate.write("armed\n")
        with self.assertRaises(ValueError):
            gate.write("armed\n")
        self.assertFalse(pipe.getvalue())

    def test_timestamp_mutations(self):
        self.assertEqual(bracket(-10, [-9, -8, -5, 45]), 5)
        for stamps in ([-11, -8, -5, 45], [-9, -8, -5, 4], [-9, -8, 1, 45], [-9, -8, -11, 45]):
            with self.assertRaises(ValueError):
                bracket(-10, stamps)

    def test_plausible_delay_is_indistinguishable(self):
        self.assertEqual(bracket(-10, [-9, -8, -5, 45]), bracket(-10, [-9, -7, -5, 45]))


class ProcessOrder(TestCase):
    def setUp(self):
        from .capture import MODES, ORDER
        numbers = iter(range(1, 1000))
        self.rows = [dict(run=i, arm=arm, reader=mask, mode=mode, queued=q,
                          hashes=["1" * 64, ("2" if arm == "first" else "3") * 64],
                          readerClock=[[[0] * 5 + [next(numbers)], [0] * 5 + [next(numbers)]]],
                          **({"wait": []} if mode == "waiting" else {}))
                     for i, (arm, mask) in enumerate(ORDER)
                     for mode in (MODES if i % 2 == 0 else MODES[::-1]) for q in (1, 128)]

    def test_mixed_binaries(self):
        from .replay import split
        self.assertEqual([len(v) for v in split(self.rows).values()], [72, 72])
        self.rows[2]["hashes"][1] = "4" * 64
        with self.assertRaisesRegex(ValueError, "changed listener"):
            split(self.rows)

    def test_reversed_process(self):
        from .replay import split
        for i in range(2, 6):
            with self.subTest(counter=i):
                end = self.rows[1]["readerClock"][-1][1]
                end[i] = 1088
                self.rows[2]["readerClock"][0][0][i] = 1087
                with self.assertRaisesRegex(ValueError, "counter reversed"):
                    split(self.rows)
                end[i] = 0
                self.rows[2]["readerClock"][0][0][i] = 0
