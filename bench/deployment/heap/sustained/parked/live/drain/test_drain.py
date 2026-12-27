from copy import deepcopy
import unittest

from . import report


class Drain(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.graphs = report.read(report.HERE, "heap")
        cls.trials = report.read(report.HERE, "timing")
        cls.ids = report.check_heap(cls.graphs)

    def test_replay(self):
        report.check_timing(self.trials, self.ids)
        waves = [r for r in self.trials if r["case"] == "waves"]
        self.assertEqual(sum(map(report.count, waves)), 5_184_000)
        self.assertEqual(sum(map(report.count, self.trials)), 5_188_320)

    def test_warm_window(self):
        rows = report.read(report.HERE, "warm")
        report.check_timing(rows, self.ids, longer=True)
        self.assertEqual(sum(map(report.count, rows)), 72_000)
        rows[0]["warmup"] = 1
        with self.assertRaisesRegex(ValueError, "wrong warmup"):
            report.check_timing(rows, self.ids, longer=True)

    def test_stopped_pilot_cannot_enter_series(self):
        [pilot] = report.read(report.HERE, "stopped")
        self.assertFalse(pilot["watcher"])
        with self.assertRaisesRegex(ValueError, "failed trial"):
            report.check_timing([pilot, *self.trials[1:]], self.ids)

    def test_control_mean_in_each_round(self):
        rows = [dict(round=n, server=name, cpu_ns=v)
                for n in (1, 2) for name, v in (("repeat", 30), ("stock", 10), ("split", 20*n))]
        self.assertEqual(list(report.ratios(rows, "cpu_ns")), [1, 2])

    def test_broken_link_preserves_histogram(self):
        rows = deepcopy(self.graphs)
        next(m for m in rows[1]["methods"] if m["Name"] == "Serve")["Next"] = "outside"
        with self.assertRaisesRegex(ValueError, "wait chain"):
            report.check_heap(rows)

    def test_same_gc_bytes_different_sizes(self):
        rows = deepcopy(self.graphs)
        sizes = rows[1]["continuations"]
        sizes["88"] -= 2
        for size in ("80", "96"):
            sizes[size] = sizes.get(size, 0) + 1
        with self.assertRaisesRegex(ValueError, "GC graph disagrees"):
            report.check_heap(rows)

    def test_peer_lost_during_capture(self):
        rows = deepcopy(self.graphs)
        rows[1]["between"]["established"] -= 1
        with self.assertRaisesRegex(ValueError, "TCP"):
            report.check_heap(rows)

    def test_disposed_count_does_not_override_kernel(self):
        rows = deepcopy(self.graphs)
        rows[2]["owners"]["disposed"] -= 1
        with self.assertRaisesRegex(ValueError, "socket disposal"):
            report.check_heap(rows)

    def test_reject_incomplete_or_mismatched_trials(self):
        for index, change in ((0, {"watcher": False}), (0, {"checked": 0}),
                              (0, {"cycle_ns": 1}), (0, {"server": "split"}),
                              (6, {"library": self.ids["split"][0]}), (9, {"samples": []})):
            with self.subTest(change=change):
                rows = self.trials.copy()
                rows[index] = dict(rows[index], **change)
                with self.assertRaises(ValueError):
                    report.check_timing(rows, self.ids)
        with self.assertRaises(ValueError):
            report.check_timing(self.trials[:-1], self.ids)
