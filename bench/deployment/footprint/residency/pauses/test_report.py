"""Controls for the two independent clocks and their archived projection."""
from collections import Counter
from itertools import combinations, combinations_with_replacement, product
import json
import unittest

from . import pacing, report


class ClockTests(unittest.TestCase):
    def setUp(self):
        with (report.HERE / "trials.jsonl").open() as source:
            next(source)
            self.rows = list(map(json.loads, source))
        self.row = self.rows[0]
        self.events = self.row["events"]

    def test_small_windows(self):
        offsets = combinations_with_replacement(range(5), 2)
        intervals = list(combinations(range(7), 2))
        for (lo, hi), (r, f), (a, b) in product(offsets, intervals, intervals):
            hits = [bool(set(range(o + r, o + f)).intersection(range(a, b)))
                    for o in range(lo, hi + 1)]
            want = "always" if all(hits) else "maybe" if any(hits) else "never"
            self.assertEqual(report.overlap(lo, hi, r, f, a, b), want)

    def test_first_misses(self):
        for scheduled in (False, True):
            counts = Counter()
            for row in self.rows:
                outcomes = report.decisions(row, report.check(row), [], [], scheduled)
                counts.update(label for kind, label, _ in outcomes if kind == "first")
            self.assertEqual(counts, {"always": 1, "never": 15})

    def test_projection(self):
        self.assertEqual(pacing.render(self.rows, True), pacing.TRACE.read_text())

    def test_early_target(self):
        trace = pacing.TRACE.read_text()
        pacing.check_grid(trace)
        early = trace.replace("target(1) 50000000", "target(1) 25000000", 1)
        self.assertRaisesRegex(ValueError, "changed driver grid", pacing.check_grid, early)

    def test_constant_clock_shift(self):
        # A single shift may move the two forced suspensions anywhere
        # inside the calibration bracket. Include warmup events too.
        results, gaps = Counter(), []
        for row in self.rows:
            go, latest, _ = report.check(row)
            left, right = row["calibration"]
            intervals = row["events"]["intervals"]
            forced = [t for t, _, why in row["events"]["starts"] if why == 17]
            markers = [(a, b) for a, b in intervals if any(a <= t < b for t in forced)]
            earliest = go - (right - markers[-1][1])
            latest -= left - markers[0][0]
            for (due, _, _, finish, _), (inherited, _, late) in report.paced.timeline(row):
                if not late or inherited:
                    continue
                # Compare the outer envelope and the common intersection
                # directly, independently of the overlap classifier.
                gap = min(max(earliest + due - b, a - latest - finish) for a, b in intervals)
                if gap >= 0:
                    gaps.append(gap)
                    results["never"] += 1
                elif any(latest + due < b and a < earliest + finish for a, b in intervals):
                    results["always"] += 1
                else:
                    results["maybe"] += 1
        self.assertEqual(results, {"always": 1, "never": 15})
        self.assertEqual(min(gaps), 1_279_311)

    def test_lost_events(self):
        self.events["eventsLost"] = 1
        self.assertRaisesRegex(ValueError, "unusable trace", report.check, self.row)

    def test_wrong_frequency(self):
        self.events["ticksPerSecond"] //= 1000
        self.assertRaisesRegex(ValueError, "unusable trace", report.check, self.row)

    def test_impossible_origin(self):
        times = self.row["sample_times"]
        times[3] = times[2] + self.row["wall_ns"] - 1
        self.assertRaisesRegex(ValueError, "impossible origin", report.check, self.row)

    def test_false_calibration(self):
        self.row["calibration"][0] = self.row["calibration"][1] - 1
        self.assertRaisesRegex(ValueError, "calibration", report.check, self.row)

    def test_missing_window(self):
        t = next(t for t, _, _ in self.events["starts"] if t > 0)
        intervals = self.events["intervals"]
        intervals.remove(next(pair for pair in intervals if pair[0] <= t < pair[1]))
        self.assertRaisesRegex(ValueError, "missing suspension", report.check, self.row)

    def test_missing_collection(self):
        starts = self.events["starts"]
        starts.remove(next(s for s in starts if s[0] > 0))
        self.assertRaisesRegex(ValueError, "counters disagree", report.check, self.row)
