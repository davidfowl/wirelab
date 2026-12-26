"""Keep early growth, full-run growth and individual increases distinct."""
from pathlib import Path
from unittest import TestCase

from ..report import read
from .replay import check_lean, growth, rollup, verify


class Controls(TestCase):
    def test_cold_and_late(self):
        # The last rise is below the high in period two.
        cold = growth([20000, 22004] + [20000] * 9 + [20004])
        self.assertEqual((cold["cold_miss"], cold["growth_miss"]), (1, 0))
        self.assertEqual((cold["last_rise"], cold["late_rises"]), (12, 1))
        late = growth([20000] * 6 + [22004] * 6)
        self.assertEqual((late["cold_miss"], late["growth_miss"], late["last_rise"]), (0, 1, 7))

    def test_equal_limit_and_no_rise(self):
        exact = growth([20000] * 6 + [22000] * 6)
        self.assertEqual(exact["growth_miss"], 0)
        self.assertEqual(growth([22000] + [20000] * 11)["last_rise"], 0)

    def test_distinct_rollup(self):
        # Anonymous and private dirty pages can overlap.
        row = dict(quiet_kib=19900, ceiling_kib=20000, quiet_rollup_kib=20000,
                   anon_kib=18000, private_dirty_kib=15000, swap_kib=0)
        self.assertEqual(rollup([row])["quiet_over"], 0)
        self.assertEqual(rollup([row, dict(row, quiet_rollup_kib=20004), row])["quiet_over"], 1)
        for key, value in (("anon_kib", 20004), ("private_dirty_kib", 20004), ("quiet_rollup_kib", 0)):
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "quiet rollup"):
                rollup([dict(row, **{key: value})])


class Saved(TestCase):
    def setUp(self):
        self.data = [list(read(Path(__file__).parent, name))
                     for name in ("attempts.csv", "samples.csv", "waves.csv")]

    def test_complete_records(self):
        trials = verify(*self.data)
        self.assertEqual([len(table) for table in self.data], [8, 96, 288])
        self.assertEqual([r["served"] for r in trials], [1296] * 8)
        self.assertEqual(sum(r["queued_ns"] for r in trials), sum(r["queued_ns"] for r in self.data[1]))

    def test_recorded_verdicts(self):
        last = self.data[0][-1]
        for key in ("cold_miss", "last_rise", "over_peak", "quiet_over"):
            last[key] ^= 1
            with self.subTest(key=key), self.assertRaises(ValueError):
                verify(*self.data)
            last[key] ^= 1

    def test_incomplete_or_inconsistent(self):
        attempts, samples, waves = self.data
        with self.assertRaisesRegex(ValueError, "wave count"):
            verify(attempts, samples, waves[:-1])
        for row, key, value in ((attempts[1], "start", 0), (attempts[1], "sha256", "0" * 64),
                                (samples[0], "driver_ns", 0), (waves[-1], "same", 28)):
            saved = row[key]
            row[key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                verify(*self.data)
            row[key] = saved

    def test_lean_detects_changed_decision(self):
        trials = verify(*self.data)
        trials[0]["cold_miss"] ^= 1
        with self.assertRaisesRegex(ValueError, "Lean growth disagreement at start 0"):
            check_lean(self.data[1], trials)

    def test_saved_chart(self):
        from xml.etree import ElementTree
        from .chart import render

        folder = Path(__file__).parent
        chart = render(folder)
        self.assertEqual(chart, (folder / "quiet.svg").read_text())
        curves = ElementTree.fromstring(chart).findall(".//{*}polyline")
        self.assertEqual(len(curves), 8)
        self.assertEqual([len(line.attrib["points"].split()) for line in curves], [12] * 8)
