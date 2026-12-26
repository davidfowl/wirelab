"""Keep the probe, ownership and body-size checks independent."""
import unittest
from pathlib import Path

from .capture import COUNT, decode
from .replay import quiet_window, replay, roles, verify_roles

HERE = Path(__file__).parent


class Counters(unittest.TestCase):
    def setUp(self):
        self.up = [3] * 8 + [0] * (COUNT - 8)
        self.echo = [3] * 28 + [0] * (COUNT - 28)
        self.probes = [0] * (COUNT - 1) + [21]

    def test_layout(self):
        raw = b"1 2 3 " * COUNT
        self.assertEqual(decode(raw), [[i] * COUNT for i in (1, 2, 3)])
        for bad in (raw + b"0", raw[:-3], raw.replace(b"2", b"-1", 1)):
            with self.assertRaisesRegex(ValueError, "counters"):
                decode(bad)

    def test_same_echo_count(self):
        self.assertEqual(roles(self.up, self.echo, self.probes, 21), set(range(8, 28)))
        verify_roles([(3, 3, False), (0, 3, True), (0, 0, False), (2, 2, False)])

    def test_wrong_worker(self):
        self.echo[0] -= 1
        self.echo[1] += 1
        with self.assertRaisesRegex(ValueError, "successor"):
            roles(self.up, self.echo, self.probes, 21)

    def test_excess_visits(self):
        for group in (self.up, self.echo):
            group[0] -= 1
            group[1] += 1
        with self.assertRaisesRegex(ValueError, "successor"):
            roles(self.up, self.echo, self.probes, 21)

    def test_shared_probe(self):
        self.probes[-1], self.probes[8] = 0, 21
        with self.assertRaisesRegex(ValueError, "persistent probe"):
            roles(self.up, self.echo, self.probes, 21)

    def test_label_permutation_is_invisible(self):
        # Two different assignments have exactly the same totals.
        self.up[0], self.up[8] = 0, 3
        self.assertEqual(roles(self.up, self.echo, self.probes, 21), {0, *range(9, 28)})

    def test_poll_floor(self):
        quiet_window(10, 2_100_000_010, 8, 0)
        for sent, count, period in ((11, 7, 0), (2_100_000_010, 8, 1), (3_000_000_000, 1, 0)):
            with self.assertRaisesRegex(ValueError, "before quiet"):
                quiet_window(10, sent, count, period)
