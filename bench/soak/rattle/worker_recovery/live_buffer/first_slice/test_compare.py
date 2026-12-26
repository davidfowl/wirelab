"""Controls for policy assignment, order and early misses."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from . import compare

HERE = Path(__file__).resolve().parent
BUILDS = json.loads((HERE / "builds.json").read_text())


class Paired(unittest.TestCase):
    def test_swapped_labels(self):
        with self.assertRaisesRegex(ValueError, "wrong allocation policy"):
            compare.check_builds({"reserve": BUILDS["grow"], "grow": BUILDS["reserve"]}, BUILDS)

    def test_same_binary(self):
        with self.assertRaisesRegex(ValueError, "same binary"):
            compare.check_builds(dict.fromkeys(BUILDS, BUILDS["grow"]), BUILDS)

    def test_overlapping_traffic(self):
        intervals = {(policy, i): (4 * i + 2 * j + 1, 4 * i + 2 * j + 2)
                     for i in range(6) for j, policy in enumerate(compare.order(i))}
        compare.check_order(intervals)
        intervals["reserve", 0] = (1, 4)
        with self.assertRaisesRegex(ValueError, "traffic order"):
            compare.check_order(intervals)

    def test_first_miss_keeps_every_pair(self):
        calls = []

        def fake_series(binary, folder, files):
            def record(start):
                calls.append((binary, start))
                return len(calls) == 1
            return BUILDS[binary], record

        with (TemporaryDirectory() as work, patch.object(compare, "series", fake_series),
              patch.object(compare, "payloads")):
            self.assertEqual(compare.capture(Path(work) / "trial", compare.POLICIES, BUILDS), 1)
        self.assertEqual(calls, [(name, i) for i in range(6)
                                 for name in (("reserve", "grow") if i % 2 else ("grow", "reserve"))])

    def test_both_archives(self):
        for folder in ("records", "review"):
            results = compare.compare(HERE / folder, BUILDS)
            for rows in results.values():
                self.assertEqual(sum(r["served"] for r in rows), 1944)
                self.assertTrue(any(r["misses"] for r in rows))
