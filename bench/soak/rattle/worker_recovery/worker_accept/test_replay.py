"""Keep observed wake, handover, cold and CPU checks bound to the new files."""
from unittest import TestCase

from . import replay


class Archive(TestCase):
    def setUp(self):
        folder = replay.HERE / "first"
        self.order = replay.gate.cold.load(folder / "inherit")
        self.flags = replay.records(folder / "inherit.jsonl")
        self.pins = replay.records(folder / "leaders.jsonl")[0]["hashes"]

    def trials(self):
        return replay.trials(self.order, self.flags, False, self.pins, replay.previous.pages.LAUNCHER)

    def test_page_flags(self):
        self.flags[-1]["listener"] = 0
        with self.assertRaisesRegex(ValueError, "wrong THP policy"):
            self.trials()

    def test_no_exchanged_option(self):
        self.pins["narrow"] = self.pins["port"]
        with self.assertRaises(ValueError):
            self.trials()

    def test_handover(self):
        row = next(r for r in replay.records(replay.HERE / "transfer.jsonl") if r["case"] == "tight")
        replay.handover.check(row, "tight")
        row["clients"]["3"] = "n"
        with self.assertRaises(ValueError):
            replay.handover.check(row, "tight")

    def test_poll_identity(self):
        first, second = replay.records(replay.HERE / "wake.jsonl")
        for row, arm in ((first, "port"), (second, "narrow")):
            replay.wake.check(row, arm, self.pins[f"{arm}_hold"])
        # Even relabelling the digest and the option fails to make the
        # same four events demonstrate a different poll prefix.
        first.update(arm="narrow", sha256=second["sha256"])
        with self.assertRaisesRegex(ValueError, "first polls"):
            replay.wake.check(first, "narrow", self.pins["narrow_hold"])

    def test_lost_progress(self):
        row = next(r for r in self.order[1] if r["work"] == "mixed" and r["build"] == "narrow")
        for key in ("steady_min", "server_cpu_ns", "driver_ns", "free"):
            old = row[key]
            row[key] = 0
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.trials()
            row[key] = old

    def test_dropped_quiet_miss(self):
        row = next(r for r in self.order[0] if r["misses"])
        row["misses"] -= 1
        with self.assertRaisesRegex(ValueError, "missing driver miss"):
            self.trials()

    def test_erased_peak(self):
        row = next(r for r in self.order[0] if r["over_peak"])
        row["over_peak"] = 0
        with self.assertRaisesRegex(ValueError, "lost sampled excess"):
            self.trials()

    def test_partial_reader_counts_and_gaps(self):
        # Smaller RSS alone need not pass. Keep both quiet endpoints
        # and the cost of late worker activation from these two starts.
        for name, expected in (("first", [(37, 2588, 124), (30, 2268, 0)]),
                               ("review", [(35, 2628, 50), (23, 2372, 0)])):
            series = replay.HERE / name
            trials = replay.trials(replay.gate.cold.load(series / "inherit"),
                                   replay.records(series / "inherit.jsonl"), name == "review",
                                   self.pins, replay.previous.pages.LAUNCHER)
            partial = {r["build"]: r for r in trials if r["work"] == "partial"}
            for arm, values in zip(replay.GATES, expected, strict=True):
                r = partial[arm]
                self.assertEqual((sum(r["first_reads"]), r["quiet_series"][-1], r["needed"]), values)

    def test_page_step_does_not_clear_growth(self):
        series = replay.HERE / "review"
        trials = replay.trials(replay.gate.cold.load(series / "inherit"),
                               replay.records(series / "inherit.jsonl"), True,
                               self.pins, replay.previous.pages.LAUNCHER)
        row, = [r for r in trials if (r["work"], r["build"]) == ("mixed", "narrow")]
        self.assertEqual(row["quiet_series"], [4164, 5980])
        self.assertEqual(row["huge"], [0, 2048])
        self.assertEqual(row["other_rss"], [4164, 3932])
        self.assertEqual((row["needed"], row["residual"], row["misses"]), (1400, 0, 1))
