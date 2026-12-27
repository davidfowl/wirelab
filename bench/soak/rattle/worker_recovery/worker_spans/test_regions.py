"""Synthetic span controls and mutations of the native samples."""
from pathlib import Path
import subprocess
from unittest import TestCase

from . import capture, replay


class Geometry(TestCase):
    def setUp(self):
        self.pages = capture.PAGES
        self.frames = {i: capture.BELOW + i * self.pages for i in range(64)}

    def test_merged_mapping_counts_only_once(self):
        end = 64 * self.pages + 512
        areas = [(0, end, 400), (end, end + 512, 92)]
        self.assertEqual(capture.classify(areas, self.frames),
                         [[0, 2048, 92], [64, end * 4, 400]])

    def test_frame_inside_but_region_crosses(self):
        with self.assertRaisesRegex(ValueError, "region crosses"):
            capture.classify([(1, 64 * self.pages, 400)], self.frames)

    def test_overlapping_workers(self):
        self.frames[1] -= 1
        with self.assertRaisesRegex(ValueError, "overlapping regions"):
            capture.classify([(0, 64 * self.pages, 400)], self.frames)

    def test_present_bit_edges(self):
        data = bytearray(8 * self.pages)
        for i in (0, capture.BELOW - 65, capture.BELOW - 64, capture.BELOW, self.pages - 1):
            data[8*i + 7] = 128
        self.assertEqual(capture.outside(data, 1 + 2**64), [2, 1])
        with self.assertRaisesRegex(ValueError, "band changed"):
            capture.outside(data, 1)
        with self.assertRaisesRegex(ValueError, "short region"):
            capture.outside(data[:-8], 1)


class Evidence(TestCase):
    def setUp(self):
        self.sample = replay.records(replay.HERE / "first-regions.jsonl")[0]
        self.band = replay.records(replay.HERE / "joint/first-bands.jsonl")[0]
        self.cut = replay.records(replay.HERE / "joint/first/inherit/quiet.jsonl")[0]

    def part(self):
        return replay.part(self.sample, self.band, self.cut, 0)

    def test_observed_partition(self):
        row = self.part()
        self.assertEqual((row["band"], row["deep"], row["top"], row["rest"]), (800, 0, 256, 32))
        self.assertEqual(row["multiples"] + row["separate"], 504)

    def test_false_region_total(self):
        self.sample["areas"][-1][-1] -= 4
        with self.assertRaisesRegex(ValueError, "map totals"):
            self.part()

    def test_impossible_mask(self):
        self.sample["bands"][1] ^= 2
        with self.assertRaisesRegex(ValueError, "wrong poll bands"):
            self.part()

    def test_edge_bound(self):
        self.sample["edges"][1][0] = capture.PAGES
        with self.assertRaisesRegex(ValueError, "edge counts"):
            self.part()

    def test_balanced_transfer_can_pass(self):
        # One misplaced resident page can mislead the size grouping
        # while agreeing with the original totals and all band masks.
        before = self.part()
        rows = self.sample["areas"]
        rows[0][2] -= 4
        rows[1][2] += 4
        rows.sort()
        after = self.part()
        self.assertEqual(before["frames"], after["frames"])
        self.assertEqual(before["multiples"] + 4, after["multiples"])


class Bound(TestCase):
    def test_growth_and_shrinkage(self):
        self.assertEqual(replay.gap(2584, 3172, 0, 84), 246)
        self.assertEqual(replay.gap(1000, 1140, 50, 90), 0)
        self.assertEqual(replay.gap(1000, 1140, 90, 50), 40)

    def test_mutation_loses_exact_limit(self):
        text = Path(__file__).with_name("Regions.lean").read_text()
        changed = text.replace("11 * first < 10", "11 * first ≤ 10")
        self.assertNotEqual(changed, text)
        p = subprocess.run(["lean", "-DwarningAsError=true", "--stdin"], input=changed,
                           text=True, capture_output=True, timeout=90)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("counterexample", p.stdout)
