"""Control worker attribution separately from the existing resource checks."""
from pathlib import Path
from unittest import TestCase

from ..report import read
from .replay import COUNT, counters, coverage, series, summarize


class WorkerCounts(TestCase):
    def test_probe_then_traffic(self):
        # ID 0 starts on probes, ID 1 sees both kinds in one round.
        rows = [((-1, "traffic"), (0, 0)), ((-1, "probes"), (2, 0)),
                ((0, "traffic"), (26, 30)), ((0, "probes"), (2, 3))]
        visits = ((("empty", 1, *key), values + (0,) * (COUNT - 2)) for key, values in rows)
        samples = [dict(initial_kib=3000, quiet_kib=4000, served=48, refused=8)]
        start, wave = coverage(dict(work="empty", start=1), samples, visits)
        self.assertEqual((start["seen_any"], start["seen_probe_only"]), (1, 1))
        self.assertEqual((wave["new_any"], wave["new_traffic"]), (1, 2))
        self.assertEqual((wave["seen_any"], wave["seen_probe_only"]), (2, 0))


class Saved(TestCase):
    def setUp(self):
        here = Path(__file__).parent
        self.attempts = list(read(here, "attempts.csv"))
        self.samples = list(read(here, "samples.csv"))
        self.visits = list(counters(here))

    def check(self):
        return summarize(self.attempts, self.samples, self.visits)

    def test_saved_counts(self):
        trials, waves = self.check()
        self.assertEqual((len(trials), len(self.samples), len(waves)), (16, 44, 30))
        for row in waves:
            self.assertEqual(row["seen_any"], row["seen_traffic"] + row["seen_probe_only"])
            self.assertLessEqual(row["seen_any"], COUNT)

    def test_snapshot_order_and_coverage(self):
        self.visits.append(self.visits[-1])
        with self.assertRaisesRegex(ValueError, "extra snapshot"):
            self.check()
        self.visits.pop()
        del self.visits[1]
        with self.assertRaisesRegex(ValueError, "snapshot order"):
            self.check()

    def test_wrong_counts(self):
        for index, message in ((1, "startup probes"), (2, "traffic heads")):
            key, values = self.visits[index]
            self.visits[index] = key, (values[0] + 1, *values[1:])
            with self.assertRaisesRegex(ValueError, message):
                self.check()
            self.visits[index] = key, values

    def test_decrease_hidden_by_same_total(self):
        key, counts = self.visits[4]  # Second empty-upload wave
        i = next(i for i, value in enumerate(self.visits[2][1]) if value)
        moved = list(counts)
        moved[(i + 1) % COUNT] += moved[i]
        moved[i] = 0
        self.visits[4] = key, tuple(moved)
        with self.assertRaisesRegex(ValueError, "counter decreased"):
            self.check()

    def test_setup_outside_traffic(self):
        self.samples[1]["setup_cpu_ns"] = 42
        with self.assertRaisesRegex(ValueError, "setup clock"):
            self.check()

    def test_equal_setup(self):
        trials, waves = series(Path(__file__).parent, paired=True)
        self.assertEqual((len(trials), len(waves)), (8, 16))
        for wave in waves:
            if wave["period"] == -1:
                self.assertEqual((wave["heads"], wave["probes"]), (0, 132))
                if wave["work"] == "reuse":
                    self.assertLessEqual(wave["seen_any"], 4)
            else:
                self.assertEqual(wave["heads"], 56)

    def test_pre_wave_peak_counts(self):
        peak = self.samples[0]["ceiling_kib"] + 1
        self.samples[0]["initial_kib"] = peak
        with self.assertRaisesRegex(ValueError, "running peak"):
            self.check()
        for row in self.samples[:3]:
            row["high_kib"] = peak
        self.attempts[0]["over_peak"] = 1
        self.assertEqual(self.check()[0][0]["high"], peak)
