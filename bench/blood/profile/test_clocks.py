import os
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

from . import clocks


class ProcessWindows(unittest.TestCase):
    def test_brackets_and_thread_churn(self):
        # Two processes. One TID was recycled and one worker changed names.
        first = {(5, 5, 1): (b"master", 40, 7, 3), (5, 6, 1): (b"old", 10, 7, 1)}
        last = {(5, 5, 1): (b"master", 80, 9, 4), (5, 6, 8): (b"new", 1, 1, 1)}
        worker = {(7, 7, 2): (b"worker", 20, 3, 2), (7, 8, 3): (b"job", 9, 3, 2)}
        final = {(7, 7, 2): (b"worker", 90, 8, 5), (7, 8, 3): (b"idle", 90, 9, 4)}
        records = [(8, 2, first), (2, 3, worker), (9, 5, last), (6, 5, final)]
        timers = [Mock(side_effect=[10, 20, 55, 60]), Mock(side_effect=[3, 15, 80, 86])]
        with (patch.object(clocks, "process_clock", side_effect=timers),
              patch.object(clocks, "_scan", side_effect=records)):
            result = clocks.end(clocks.begin(iter([7, 5])), [5, 7])
        self.assertEqual(result, dict(cpu_ns=100, outer_ns=133, run_ns=110, residual_ns=-10,
                                      user_ticks=5, system_ticks=5, hz=os.sysconf("SC_CLK_TCK"),
                                      processes=2, wait_ns=7, slices=4, matched=2, renamed=1,
                                      lost=1, added=1))

    def test_tick_fields_and_leader_identity(self):
        stat = b"7 (a tricky) name) S " + b"0 " * 10 + b"31 42 99 99 0 0 0 0 17"
        tasks = {(7, 7, 17): (b"name", 1, 0, 0)}
        with (patch.object(Path, "read_bytes", return_value=stat),
              patch.object(clocks, "snapshot", side_effect=[tasks, {}])):
            self.assertEqual(clocks._scan(7), (31, 42, tasks))
            with self.assertRaisesRegex(ValueError, "during scan"):
                clocks._scan(7)

    def test_reject_bad_samples(self):
        for ids in ([], [1, 1], [0], [True]):
            with self.assertRaises(ValueError):
                clocks.begin(ids)
        tasks = {(5, 5, 2): (b"worker", 0, 0, 0)}
        for ids, times, last, message in (
            ([6], [1, 2, 3, 4], (4, 5, tasks), "set changed"),
            ([5], [1, 3, 2, 4], (4, 5, tasks), "clock"),
            ([5], [1, 2, 3, 4], (4, 3, tasks), "ticks"),
            ([5], [1, 2, 3, 4], (4, 5, {(5, 5, 9): (b"worker", 1, 0, 0)}), "identity"),
        ):
            with (patch.object(clocks, "process_clock", return_value=Mock(side_effect=times)),
                  patch.object(clocks, "_scan", side_effect=[(3, 4, tasks), last]),
                  self.assertRaisesRegex(ValueError, message)):
                clocks.end(clocks.begin([5]), ids)

    def test_own_process(self):
        pid = os.getpid()
        result = clocks.end(clocks.begin([pid]), [pid])
        self.assertTrue(all(type(value) is int for value in result.values()))
        self.assertGreaterEqual(result["outer_ns"], result["cpu_ns"])
        self.assertGreaterEqual(result["matched"], 1)
