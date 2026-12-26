import json
import os
import unittest
from unittest.mock import Mock, patch

from . import clocks


class ClockTests(unittest.TestCase):
    def measure(self, before, after):
        cpus = [Mock(side_effect=[100, 120]), Mock(side_effect=[500, 580])]
        with (patch.object(clocks, "threads", side_effect=[before, after]),
              patch.object(clocks, "process_clock", side_effect=cpus),
              patch.object(clocks, "monotonic_ns", side_effect=[1000, 1500])):
            return clocks.Clocks([5, 7]).start().stop()

    def test_counts_both_kinds_only_for_survivors(self):
        before = {(5, 5, 1): (10, 12), (7, 7, 2): (8, 9),
                  (5, 6, 3): (50, 90), (7, 8, 4): (70, 15)}
        after = {(5, 5, 1): (11, 17), (7, 7, 2): (10, 12), (5, 6, 9): (100, 200)}
        self.assertEqual(self.measure(before, after), dict(
            elapsed_ns=500, cpu_ns=100, switches=11, threads_before=4, threads_after=3,
            lost=2, added=1))

    def test_counter_regression_and_replaced_leader(self):
        before = {(5, 5, 1): (10, 12), (7, 7, 2): (8, 9)}
        with self.assertRaisesRegex(RuntimeError, "counter"):
            self.measure(before, dict(before) | {(7, 7, 2): (100, 8)})
        with self.assertRaisesRegex(RuntimeError, "process"):
            self.measure(before, {(5, 5, 1): (10, 12), (7, 7, 3): (8, 9)})

    def test_name_with_parenthesis(self):
        task = Mock()
        task.read_bytes.return_value = b"13 (worker) name) R " + b"0 " * 18 + b"42 10 0"
        path = Mock()
        path.__truediv__ = Mock(return_value=task)
        self.assertEqual(clocks.starttime(path), 42)

    def test_own_process(self):
        timer = clocks.Clocks([os.getpid()])
        timer.start()
        sample = timer.stop()
        self.assertGreaterEqual(sample["threads_before"], 1)
        self.assertGreaterEqual(sample["threads_after"], 1)
        self.assertEqual(json.loads(json.dumps(sample)), sample)
        with self.assertRaises(RuntimeError):
            timer.stop()
