"""Test the local retention diagnostic on recorded inputs, without a live server."""
from pathlib import Path
import unittest

from .replay import flagged, read, summarize

HERE = Path(__file__).parent
CASES = ("blood", "rattle", "dotnet")


class Retention(unittest.TestCase):
    def data(self, name):
        return read(HERE / (name + ".json.gz"))

    def test_originals(self):
        for name in CASES:
            with self.subTest(server=name):
                result = summarize(self.data(name))
                self.assertLessEqual(result["peak_kib"], result["ceiling_kib"])

    def test_warmup_has_no_exemption_from_the_absolute_ceiling(self):
        for name in CASES:
            record = self.data(name)
            limit = summarize(record)["ceiling_kib"]
            record["waves"][0]["quiet"]["rollup"]["rss_kib"] = limit + 1
            with self.subTest(server=name), self.assertRaisesRegex(ValueError, "memory ceiling"):
                summarize(record)

    def test_growing_floor_despite_flat_high_water_mark(self):
        for name in CASES:
            record = self.data(name)
            for i, row in enumerate(record["waves"]):
                row["quiet"]["rollup"]["rss_kib"] = 10000 + 500 * i
                for point in [row["quiet"], *row["samples"]]:
                    point["hwm_kib"] = 170000 if name == "dotnet" else 65000
            with self.subTest(server=name):
                self.assertTrue(summarize(record)["review_growth"])

    def test_intermediate_growth_survives_a_low_final_reading(self):
        for name in CASES:
            record = self.data(name)
            for i, row in enumerate(record["waves"]):
                row["quiet"]["rollup"]["rss_kib"] = 30000 if 30 <= i < 39 else 20000
            with self.subTest(server=name):
                self.assertTrue(summarize(record)["review_growth"])

    def test_flat_memory_and_falling_reported_peak(self):
        for name in CASES:
            record = self.data(name)
            for row in record["waves"]:
                row["quiet"]["rollup"]["rss_kib"] = 20000
            record["waves"][0]["samples"][0]["hwm_kib"] = summarize(record)["ceiling_kib"]
            with self.subTest(server=name):
                result = summarize(record)
                self.assertFalse(result["review_growth"])
                self.assertGreater(result["hwm_drops"], 0)

    def test_rattle_must_recover_both_descriptors_for_every_peer(self):
        record = self.data("rattle")
        fds = record["waves"][0]["samples"][1]["socket_fds"]
        fds[max(fds)] = 1
        with self.assertRaises(ValueError):
            summarize(record)

    def test_known_misses_stay_visible(self):
        self.assertTrue(summarize(self.data("rattle"))["review_growth"])
        self.assertEqual(summarize(self.data("dotnet"))["thread_misses"], [26, 27, 28])
        self.assertFalse(summarize(self.data("blood"))["review_growth"])

    def test_long_runs_preserve_transient_misses_even_after_recovery(self):
        expected = {"blood": [], "dotnet": [(113, "full", 10, 11)],
                    "rattle": [(111, "recovered", 2, 4)]}
        for name, misses in expected.items():
            result = summarize(self.data(name + "-120"))
            with self.subTest(server=name):
                self.assertEqual(result["waves"], 120)
                self.assertEqual(result["socket_misses"], misses)
                self.assertEqual(result["thread_misses"], [100, 101, 102, 103] if name == "dotnet" else [])
                self.assertFalse(result["review_growth"])
                self.assertEqual(flagged(result), bool(misses))

    def test_detect_an_extra_descriptor_from_the_first_wave(self):
        for name in CASES:
            record = self.data(name)
            for row in record["waves"]:
                row["quiet"]["fds"] += 1
            with self.subTest(server=name), self.assertRaisesRegex(ValueError, "quiet file descriptors"):
                summarize(record)

    def test_short_schedule_cannot_be_relabelled(self):
        for name in CASES:
            record = self.data(name)
            record["cadence"] = 30
            with self.subTest(server=name), self.assertRaisesRegex(ValueError, "earlier than scheduled"):
                summarize(record)

    def test_incomplete_and_interrupted_runs(self):
        for change in (lambda r: r.update(drained=False),
                       lambda r: r["waves"].pop(),
                       lambda r: r["waves"][0]["samples"][-1].update(free=0),
                       lambda r: r["waves"][0].update(refusal=[]),
                       lambda r: r["waves"][1]["quiet"]["listener"].update(inode=0),
                       lambda r: r["waves"][-1]["quiet"].update(queued=1),
                       lambda r: r["waves"][-1]["quiet"].update(fds=180),
                       lambda r: r["waves"][4]["quiet"].update(sockets=10),
                       lambda r: r["outcomes"].update(ApplicationFailed=1),
                       lambda r: r.update(attempt_log=""),
                       lambda r: r["waves"][-1].update(recovery_ns=5_000_000_001)):
            for name in CASES:
                record = self.data(name)
                change(record)
                with self.subTest(server=name, change=change), self.assertRaises(ValueError):
                    summarize(record)
