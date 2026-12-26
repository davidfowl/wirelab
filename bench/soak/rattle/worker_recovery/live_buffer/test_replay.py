"""Challenge the evidence without changing the production thresholds."""
from pathlib import Path
import unittest

from bench.soak import run
from ..report import read
from .capture import SLOTS
from .replay import summarize, verify_start

HERE = Path(__file__).resolve().parent


class Replay(unittest.TestCase):
    def setUp(self):
        def rows(name):
            return [r for r in read(HERE / "records", name + ".csv") if r["start"] == 1]
        self.attempt, = rows("attempts")
        self.tables = [rows(name) for name in ("samples", "waves", "uploads", "gets", "probes")]
        self.samples, self.waves, self.uploads, self.gets, self.probes = self.tables
        verify_start(1, self.attempt, *self.tables)

    def rejects(self, reason):
        with self.assertRaisesRegex(ValueError, reason):
            verify_start(1, self.attempt, *self.tables)

    def test_charged_but_empty(self):
        self.probes[0].update(count=0, after=0)
        self.rejects("paused workers")

    def test_missing_prefix(self):
        self.probes[0]["slots"] = self.probes[0]["capacity"] = SLOTS * (run.LARGEST - 1) - 1
        self.rejects("vector capacity")

    def test_early_tail(self):
        self.waves[0]["tails"] = self.probes[0]["received"] - 1
        self.rejects("outside pause")

    def test_delayed_get(self):
        self.gets[0]["complete"] = self.probes[0]["sent"] + 1
        self.rejects("GET outside pause")

    def test_spurious_cleanup(self):
        self.probes[1]["trim"] = 1
        self.rejects("wrong release")

    def test_wrong_clock(self):
        self.probes[0]["begin"] = self.probes[0]["sent"] - 1
        self.rejects("probe clocks")

    def test_returned_credit(self):
        self.probes[1]["credit"] -= 1
        self.rejects("wrong credit")

    def test_peak(self):
        self.probes[0]["after_kib"] = self.samples[0]["ceiling_kib"] + 1
        self.rejects("snapshot peak")

    def test_dropped_failure(self):
        self.attempt["misses"] = 0
        self.rejects("missing driver miss")

    def test_extra_interrupt(self):
        self.samples[0]["reset"] = 1
        self.rejects("interrupted exchange")

    def test_socket_collision(self):
        for record in self.probes:
            if record["period"] == 0:
                record["port"] = self.uploads[0]["port"]
        self.rejects("socket collision")

    def test_first_connection_before_period(self):
        self.uploads[0]["connect"] = 1
        self.rejects("turnover span")

    def test_stale_grant(self):
        self.uploads[SLOTS]["connect"] = self.waves[0]["finish"] - 1
        self.rejects("grant chronology")

    def test_archives(self):
        for directory in ("records", "review"):
            results, _ = summarize(HERE / directory)
            self.assertEqual(sum(r["served"] for r in results), 1944)
