from collections import Counter
from itertools import permutations
import os
import unittest
from unittest.mock import patch

from ...idle_buffers.input.adaptive.latency.report import Turn
from .report import expected, intervals, plain, timed
from .run import MODES, schedule, setting


class Schedules(unittest.TestCase):
    def test_position_and_predecessor(self):
        groups = list(schedule())
        self.assertEqual(len(groups), 8)
        for square in (groups[:4], groups[4:]):
            for group in [*square, *zip(*square)]:
                self.assertCountEqual(group, MODES.keys())
            pairs = [pair for group in square for pair in zip(group, group[1:])]
            self.assertEqual(Counter(pairs), Counter(permutations(MODES, 2)))

    def test_setting_cleanup(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(RuntimeError):
                with setting("inline"):
                    self.assertEqual(os.environ["DOTNET_SYSTEM_NET_SOCKETS_THREAD_COUNT"], "1")
                    raise RuntimeError
            with setting("repeat"):
                self.assertEqual(dict(os.environ), {})
            with setting("nospin"):
                self.assertEqual(os.environ["DOTNET_ThreadPool_UnfairSemaphoreSpinLimit"], "0")
                with self.assertRaises(ValueError), setting("default"):
                    pass

    def test_incomplete_and_reordered_launches(self):
        header = ("round,position,mode,requests,new_connections,final_sweep,cpu_ns,wall_ns,"
                  "p50_us,p99_us,allocated,gen0,gen2,pss_kib,rss_kib")
        rows = [f"{r},{p},{mode},20000,0,1000,9,10,3,7,100,2,0,11,12" for r, p, mode in expected()]
        self.assertEqual(len(plain([header, *rows])["default"]), 8)
        for bad in (rows[:-1], rows[::-1], rows + rows[:1], [rows[0].replace(",0,1000", ",1,1000"), *rows[1:]]):
            with self.assertRaises(ValueError):
                plain([header, *bad])
        with self.assertRaises(ValueError):
            timed(['[1,2,"default",[]]'])

    def test_rank_is_per_leg(self):
        # Two long inbound legs, two different long outbound legs.
        turns = [Turn(100, 0, 100, 1, 4, 5, 95, 1, gap)
                 for gap in [10] * 96 + [2, 2, 90, 90]]
        result = intervals(turns, 5)
        self.assertEqual((result["before_lo"], result["before_hi"]), (0.090, 0.095))
        self.assertEqual((result["after_lo"], result["after_hi"]), (0.088, 0.093))
        self.assertGreater(result["before_lo"] + result["after_lo"], result["p99"])
