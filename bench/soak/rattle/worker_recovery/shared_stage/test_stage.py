"""Negative controls for the staging classifier and the unchanged burst checks."""
from copy import deepcopy
import json
from unittest import TestCase

from . import check, probe
from ..report import read


class Stage(TestCase):
    def test_ordinary_and_charged(self):
        plans = list(probe.plans())
        for arm in ("ordinary", "charged"):
            with (probe.HERE / f"{arm}.jsonl").open() as stream:
                for row, plan in zip(map(json.loads, stream), plans, strict=True):
                    events = probe.maps.summary(row["maps"], 0, charged=False)
                    with self.subTest(arm=arm, kind=plan[0][0]), self.assertRaisesRegex(ValueError, "mapping count|first stage"):
                        probe.shared(events, probe.interval(plan, probe.LOCAL), probe.interval(plan, probe.STAGE))

    def test_direct_offers(self):
        def offer(offset, width):
            return 8192, 63, 4194304, 63 + offset, width, 1

        for boundary in (32768, 524192):
            probe.offers([offer(boundary - 16384, 16384), offer(boundary + 1, 16384)], "fixed")
            with self.assertRaisesRegex(ValueError, "direct crossing"):
                probe.offers([offer(boundary - 16383, 16384)], "fixed")
            # A capacity-width offer can also be an ordinary buffered refill.
            probe.offers([offer(boundary, 8192)], "fixed")

        short = [(8192, 63, 65536, 63 + 30000, 16384, 4096)]
        probe.offers(short, "fixed")
        with self.assertRaisesRegex(ValueError, "direct crossing"):
            probe.offers(short, "chunk")

    def test_map_controls(self):
        first = (100, "mmap", 524288, 0)
        last = (999999, "mremap", 524288, 4718592)
        bounds = ((100, 101), (999999, 1000000))
        probe.shared([first, last], *bounds)
        with self.assertRaisesRegex(ValueError, "first stage"):
            probe.shared([first, last], (101, 102), bounds[1])
        with self.assertRaisesRegex(ValueError, "full mapping"):
            probe.shared([first, last], bounds[0], (1000000, 1000001))
        with self.assertRaisesRegex(ValueError, "mapping count"):
            probe.shared([first, (500000, "mremap", 524288, 1048576), last], *bounds)
        # The signature excludes smaller unrelated mappings. It cannot
        # identify the owner of either matching allocation.
        probe.shared([first, (500000, "mmap", 4096, 0), last], *bounds)


class Bursts(TestCase):
    @classmethod
    def setUpClass(cls):
        work = probe.HERE / "work"
        cls.attempts = list(read(work, "attempts.csv"))
        cls.samples = list(read(work, "samples.csv"))
        cls.pins = {row["build"]: row["sha256"] for row in cls.attempts}

    def test_progress_and_credit(self):
        self.assertEqual(len(check.trials(self.attempts, self.samples, self.pins)), 12)
        for key, value in (("threads", 1), ("driver_ns", 0), ("free_during", 1),
                           ("prefix_bytes", 7), ("free", 0), ("steady_min", 0)):
            samples = deepcopy(self.samples)
            next(row for row in samples if row["work"] == "partial")[key] = value
            with self.subTest(field=key), self.assertRaises(ValueError):
                check.trials(self.attempts, samples, self.pins)

    def test_peak(self):
        attempts = deepcopy(self.attempts)
        attempts[0]["over_peak"] ^= 1
        with self.assertRaisesRegex(ValueError, "lost sampled excess"):
            check.trials(attempts, self.samples, self.pins)

    def test_preserve_partial_miss(self):
        attempts = deepcopy(self.attempts)
        row = next(r for r in attempts if r["work"] == "partial" and r["start"] == 2)
        self.assertEqual(row["misses"], 1)
        row["misses"] = 0
        with self.assertRaisesRegex(ValueError, "missing driver miss"):
            check.trials(attempts, self.samples, self.pins)

    def test_independent_shared_trace(self):
        pin = probe.verify(probe.HERE / "review.jsonl", "shared")
        self.assertEqual(pin, self.pins["shared"])
