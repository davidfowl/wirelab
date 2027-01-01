"""Synthetic causal probe intervals on two clocks, with no network or wall time."""
from unittest import TestCase

from ..replay import SECOND
from . import witness

SEND = 10 * SECOND
START = SEND + 3 * SECOND
CUTOFF = START + 600 * SECOND


def fixture(offset=-4 * SECOND):
    exchange = dict(send_ns=SEND, stamp_ns=SEND + offset + 1, receive_ns=SEND + 2,
                    drift_ppb=1, error_ns=1)
    plan = dict(driver_start_ns=START, origin_start_ns=START + offset,
                clock_exchange=exchange, uncertainty_ns=SECOND + 3)
    # The first and last intervals straddle the boundaries by half a second.
    stamps = range(SEND - SECOND // 2, CUTOFF + SECOND, SECOND)
    rows = [[i, d + offset - 3, d, d + offset + 3] for i, d in enumerate(stamps)]
    return plan, rows


class Witness(TestCase):
    def check(self, plan, rows, expected):
        result = witness.envelope(plan, rows)
        self.assertIs(result["covered"], expected)
        self.assertEqual(result["count"], len(rows))

    def test_both_offset_signs_and_asymmetric_transit(self):
        # At one-second spacing the larger one-way delay may be at most 3 ns.
        for offset in (-4 * SECOND, 7 * SECOND):
            plan, rows = fixture(offset)
            for early in range(5):
                for late in range(5):
                    with self.subTest(offset=offset, early=early, late=late):
                        d = rows[300][2]
                        rows[300][1], rows[300][3] = d + offset - early, d + offset + late
                        self.check(plan, rows, max(early, late) <= 3)

    def test_aligned_stamps_do_not_certify_a_gap(self):
        plan, rows = fixture()
        del rows[300]
        for i, row in enumerate(rows):
            row[0] = i
        self.check(plan, rows, False)

    def test_clip_at_exchange_send_but_check_the_first_interval(self):
        plan, rows = fixture()
        rows[0][2] -= SECOND  # Only the unobserved time before send gets wider.
        self.check(plan, rows, True)
        rows[0][1] -= 1
        self.check(plan, rows, False)

    def test_cutoff_straddler_must_fit_both_limits(self):
        plan, rows = fixture()
        rows[-1][2] += 5  # Exactly five extra ns of drift in recovery.
        self.check(plan, rows, True)
        rows[-1][3] += 1  # Upper bound before cutoff still uses the original radius.
        self.check(plan, rows, False)
        rows[-1][3] -= 1
        rows[-1][2] += 1  # Lower bound after cutoff exceeds even the wider radius.
        self.check(plan, rows, False)

    def test_recovery_through_last_stamp(self):
        plan, rows = fixture()
        _, send, stamp, receive = rows[-1]
        rows.append([len(rows), send + SECOND, stamp + SECOND, receive + SECOND + 5])
        self.check(plan, rows, True)
        rows[-1][3] += 1
        self.check(plan, rows, False)

    def test_strict_bookends(self):
        for index, boundary in ((0, SEND), (-1, CUTOFF)):
            for delta in (0, 1):
                plan, rows = fixture()
                rows[index][2] = boundary + (delta if index == 0 else -delta)
                with self.assertRaises(ValueError):
                    witness.envelope(plan, rows)

    def test_malformed_even_after_a_failed_interval(self):
        plan, rows = fixture()
        rows[1][1] -= 1
        i, send, stamp, receive = rows[-1]
        for bad in ([], [i, send, stamp], [i, send, stamp, receive, 0], None,
                    [i + 1, send, stamp, receive], [i, receive, stamp, send],
                    [i, rows[-2][3] - 1, stamp, receive], [i, send, rows[-2][2], receive]):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                witness.envelope(plan, rows[:-1] + [bad])
        for field in range(4):
            for value in (-1, False, 0.0, "0"):
                with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                    first = rows[0].copy()
                    first[field] = value
                    witness.envelope(plan, [first] + rows[1:])
        rows[300][2] = rows[299][2]
        with self.assertRaises(ValueError):
            witness.envelope(plan, rows)
        for short in ([], rows[:1]):
            with self.assertRaises(ValueError):
                witness.envelope(plan, short)
