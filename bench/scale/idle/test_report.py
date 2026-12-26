import json
import unittest

from .settle import compare
from .report import check, read, NS
from .run import PAUSE_SECONDS, RECOVERY, WAVES, WARMERS


def clocks(seconds):
    return dict(cpu_ns=0, elapsed_ns=seconds*NS, switches=0,
                threads_before=6, threads_after=5, added=0, lost=1)


def trial(n):
    waves = WAVES if n == 100 else 1
    first = dict(checked=n, wall_ns=1200, wave_ns=[1000], peak_waiters=[n],
                 dispatch_us=[.1, .1, .2], write_us=[.1, .2, .2],
                 exchange_us=[.3, .7, .8], release_us=[.4, .8, 1.])
    burst = dict(first, checked=n*waves, wall_ns=waves*1500,
                 wave_ns=[1000]*waves, peak_waiters=[n]*waves)
    row = dict(server="nginx x4", clients=n, round=1, status="ok",
               first=first, burst=burst, before_kib=2, warm_kib=3, paused_kib=4,
               end_kib=6, samples_kib=[7], setup_ns=1000, cpu_ns=180,
               quiet=clocks(PAUSE_SECONDS))
    if n == 100:
        row.update(empty=clocks(10), after=[[s*NS, 6] for s in RECOVERY])
    else:
        row.update(warmers=WARMERS, shortest_gap_ns=PAUSE_SECONDS*NS,
                   gap_us=[PAUSE_SECONDS*10**6]*3)
    return row


class TestReport(unittest.TestCase):
    def test_recovery_requires_real_observations(self):
        row = trial(100)
        check(row)
        for bad in (row["after"][:2], row["after"][::-1],
                    [[NS, 1], [10*NS, 2], [60*NS-1, 3]],
                    [[NS, 1], [10*NS, 0], [60*NS, 3]]):
            with self.assertRaises(ValueError):
                check(dict(row, after=bad))
        row["after"][-1][0] += NS
        check(row)  # a late observation must stay visible

    def test_thread_loss_and_short_intervals(self):
        row = trial(100)
        for change in (dict(lost=2), dict(added=1, lost=2), dict(switches=-1),
                       dict(elapsed_ns=10*NS-1)):
            with self.assertRaises(ValueError):
                check(dict(row, empty=dict(row["empty"], **change)))

    def test_pause_contains_full_measured_interval(self):
        row = trial(1000)
        check(row)
        row["quiet"]["elapsed_ns"] += 1
        with self.assertRaisesRegex(ValueError, "missing pause"):
            check(row)

    def test_first_wave_is_part_of_burst(self):
        for n in (100, 1000):
            row = trial(n)
            row["first"]["peak_waiters"] = [n-1]
            with self.assertRaisesRegex(ValueError, "first wave mismatch"):
                check(row)
        row = trial(10000)
        row["first"]["dispatch_us"] = [.1, .2, .2]
        with self.assertRaisesRegex(ValueError, "single wave mismatch"):
            check(row)

    def test_first_wave_must_leave_time_for_later_replies(self):
        row = trial(100)
        row["first"]["wall_ns"] = row["burst"]["wall_ns"] - sum(row["burst"]["wave_ns"][1:])
        check(row)
        row["first"]["wall_ns"] += 1
        with self.assertRaisesRegex(ValueError, "first wave exceeds trial"):
            check(row)

    def test_reordered_completion_but_no_duplicates(self):
        lines = [json.dumps(trial(n)) for n in (1000, 100)]
        def parse(records):
            return read(records, 1, (100, 1000), ["nginx x4"])
        self.assertEqual(len(parse(lines)), 2)
        for bad in (lines[:1], lines+lines[:1], []):
            with self.assertRaises(ValueError):
                parse(bad)

    def test_failed_wave_cannot_supply_timings(self):
        row = trial(1000)
        row["status"] = "wave failed"
        with self.assertRaisesRegex(ValueError, "invalid failure"):
            check(row)
        del row["first"], row["burst"]
        check(row)
        with self.assertRaises(ValueError):
            check(dict(row, status="worker limit"))

    def test_successive_intervals(self):
        row = trial(100)
        row["later"] = [clocks(2), clocks(2)]
        row["quiet"]["cpu_ns"] = 20_000_000
        self.assertEqual(compare(row), [10., 0., 0.])
        row["later"].pop()
        with self.assertRaisesRegex(ValueError, "missing window"):
            compare(row)

    def test_unsupported_counts_as_a_row(self):
        row = dict(round=1, server="Blood", clients=1000, status="worker limit")
        check(row)
        with self.assertRaises(ValueError):
            check(dict(row, checked=0))
