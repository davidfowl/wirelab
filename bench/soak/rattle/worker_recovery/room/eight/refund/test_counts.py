"""Mutations of worker-local snapshots, including one the totals cannot detect."""
from unittest import TestCase
from unittest.mock import patch

from bench.soak import run
from ...measure import schedule
from . import counts


def sample(period, *, trim=True, tiny=False):
    n = counts.WAVES * period
    values = [int(trim)]
    for i in range(counts.SLOTS):
        final = n if i == 0 else 0
        values.extend([n, n if tiny else n * run.LARGEST, 8 * n if tiny else n * run.LARGEST,
                       n, final, final if trim and not tiny else 0])
    return " ".join(map(str, values)).encode()


class Refund(TestCase):
    def test_inputs(self):
        raw = sample(1)
        for broken in (raw + b" 0", raw[:-2], raw + b"x"):
            with self.assertRaises(ValueError):
                counts.parse(broken)
        for paired, eight in ((True, True), (False, False)):
            with self.assertRaisesRegex(ValueError, "one eight-worker"):
                list(schedule(paired, eight=eight, refund=True))

    def test_each_field(self):
        row = counts.parse(sample(1))
        counts.check([row], "trim", "fixed_rotate")
        for key in row:
            with self.subTest(key=key), patch.dict(row, {key: row[key] + 1}), self.assertRaises(ValueError):
                counts.check([row], "trim", "fixed_rotate")
        del row["last_7"]
        with self.assertRaisesRegex(ValueError, "missing counter"):
            counts.check([row], "trim", "fixed_rotate")

    def test_cumulative(self):
        first, second = (counts.parse(sample(n)) for n in (1, 2))
        counts.check([first, second], "trim", "chunks_keep")
        # Same totals, impossible history. Worker zero lost its last refund.
        second.update(last_0=2, released_0=2, last_1=4, released_1=4)
        with self.assertRaisesRegex(ValueError, "worker final refunds"):
            counts.check([first, second], "trim", "chunks_keep")
        # A consistent reassignment within a period is invisible.
        second.update(last_0=5, released_0=5, last_1=1, released_1=1)
        counts.check([first, second], "trim", "chunks_keep")

    def test_charge_alone_is_insufficient(self):
        for mode, work in (("trim", "tiny"), ("keep", "fixed_keep")):
            row = counts.parse(sample(1, trim=mode == "trim", tiny=work == "tiny"))
            counts.check([row], mode, work)
            row["released_0"] = row["last_0"]
            with self.assertRaisesRegex(ValueError, "release count"):
                counts.check([row], mode, work)
