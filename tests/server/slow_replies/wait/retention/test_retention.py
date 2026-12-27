"""Replay the observations and challenge what a successful GET establishes."""
import unittest

from .report import archive, check, validate_trace


class Retention(unittest.TestCase):
    def setUp(self):
        self.series = archive()

    def test_archive(self):
        check(self.series)

    def test_short_control_fails_ordinary_check(self):
        wave = self.series["short"][0]["wave1"]
        # All GETs completed, all handoff counts match. A sampled
        # intermediate charge or the final probe must catch the delta.
        with self.assertRaisesRegex(ValueError, "sample charge|outstanding charge"):
            validate_trace(wave)

    def test_stale_charge(self):
        wave = self.series["ownership"][0]["wave2"]
        wave["trace"]["remaining"] = 1
        with self.assertRaisesRegex(ValueError, "outstanding charge"):
            validate_trace(wave)

    def test_duplicate_completion(self):
        wave = self.series["ownership"][0]["wave1"]
        events = wave["trace"]["events"]
        events[1] = events[0]
        with self.assertRaisesRegex(ValueError, "request order"):
            validate_trace(wave)

    def test_lost_resume(self):
        wave = self.series["ownership"][2]["wave1"]
        event = next(e for e in wave["trace"]["events"] if e[5] > 0)
        event[6] -= 1
        with self.assertRaisesRegex(ValueError, "unbalanced calls"):
            validate_trace(wave)

    def test_accidental_tuning(self):
        self.series["park"][0]["settings"] = {"MALLOC_ARENA_MAX": "1"}
        with self.assertRaisesRegex(ValueError, "malloc settings"):
            check(self.series)

    def test_wrong_executable(self):
        self.series["ordinary"][1]["binary"] = self.series["park"][1]["binary"]
        with self.assertRaisesRegex(ValueError, "binary identity"):
            check(self.series)

    def test_short_quiet_interval(self):
        wave = self.series["ordinary"][0]["wave1"]
        wave["sampled"] = wave["ended"] + 999_999_999
        with self.assertRaisesRegex(ValueError, "quiet interval"):
            check(self.series)
