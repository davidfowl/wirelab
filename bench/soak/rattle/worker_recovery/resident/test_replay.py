"""Exercise the observer boundary and preserve observations inside a period."""
from pathlib import Path
from unittest import TestCase

from bench.soak import run
from ..report import read
from .replay import summarize, verify_waves


class WaveControls(TestCase):
    def setUp(self):
        key = dict(work="tiny", start=1, build="held", period=0)
        self.sample = dict(key, active_ns=30, wave_peak_kib=5000)
        self.waves = [dict(key, wave=i, size=1, grants=8, echoes=20, markers=8, same=29,
                           free_before=0, free_after=run.BUDGET, held=8, returned=0, polls=1,
                           held_kib=rss, after_kib=4000, elapsed_ns=10)
                      for i, rss in enumerate((4100, 5000, 4200))]

    def test_wrong_wave(self):
        verify_waves(self.sample, self.waves)
        for key, value in (("period", 1), ("wave", 0), ("size", run.LARGEST), ("grants", 7),
                           ("same", 28), ("free_before", 1), ("free_after", 0), ("held", run.BUDGET),
                           ("returned", 1), ("polls", 0), ("held_kib", 0), ("elapsed_ns", 11)):
            altered = [self.waves[0], dict(self.waves[1], **{key: value}), self.waves[2]]
            with self.subTest(key=key), self.assertRaises(ValueError):
                verify_waves(self.sample, altered)

    def test_interior_peak(self):
        with self.assertRaisesRegex(ValueError, "wave peak"):
            verify_waves(dict(self.sample, wave_peak_kib=4200), self.waves)
        self.waves[1]["after_kib"] = 6000
        with self.assertRaisesRegex(ValueError, "wave peak"):
            verify_waves(self.sample, self.waves)

    def test_unobserved_is_not_zero(self):
        sample = dict(self.sample, build="baseline", wave_peak_kib=4000)
        waves = [dict(w, build="baseline", held=-1, returned=-1, polls=0, held_kib=0) for w in self.waves]
        verify_waves(sample, waves)
        waves[0]["held"] = 0
        with self.assertRaisesRegex(ValueError, "baseline"):
            verify_waves(sample, waves)


class Saved(TestCase):
    def test_streaming_credit(self):
        here = Path(__file__).parent / "paired"
        attempts, samples, waves = (list(read(here, name)) for name in ("attempts.csv", "samples.csv", "waves.csv"))
        records = summarize(attempts, samples, waves, streaming=True)
        self.assertEqual((len(records), len(samples), len(waves)), (12, 36, 108))
        with self.assertRaisesRegex(ValueError, "trial order"):
            summarize(attempts, samples, waves)
        stream = next(w for w in waves if w["build"] == "stream")
        stream["free_before"] = 0
        with self.assertRaisesRegex(ValueError, "wave credit"):
            summarize(attempts, samples, waves, streaming=True)

    def test_complete_records(self):
        here = Path(__file__).parent
        attempts, samples, waves = (list(read(here, name)) for name in ("attempts.csv", "samples.csv", "waves.csv"))
        self.assertEqual((len(summarize(attempts, samples, waves)), len(samples), len(waves)), (12, 36, 108))
        with self.assertRaisesRegex(ValueError, "wave count"):
            summarize(attempts, samples, waves[:-1])
