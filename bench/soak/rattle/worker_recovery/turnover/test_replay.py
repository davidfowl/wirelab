"""Exercise turnover, checkout ordering and the lifetime of the shared pool."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from bench.soak import run
from ..report import read
from . import measure
from .replay import summarize, verify_period


class Controls(TestCase):
    def setUp(self):
        key = dict(work="fixed_rotate", start=1, build="pooled", period=0)
        self.sample = dict(key, active_ns=30, wave_peak_kib=5000)
        self.waves = [dict(key, wave=i, size=run.LARGEST, grants=8, echoes=20, markers=8, same=29,
                           free_before=0, free_after=run.BUDGET, held=run.BUDGET, returned=0, polls=1,
                           held_kib=5000, after_kib=4000, elapsed_ns=10, stable=21,
                           replaced=8 if i else 0, idle=2, hits=2 * i) for i in range(3)]

    def test_barrier(self):
        self.assertEqual(verify_period(self.sample, self.waves, 0, 0), (2, 4))
        for key, value in (("build", "held"), ("same", 28), ("stable", 20), ("replaced", 0),
                           ("idle", 1), ("hits", 1), ("hits", 3), ("held", 0)):
            altered = [self.waves[0], dict(self.waves[1], **{key: value}), self.waves[2]]
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                verify_period(self.sample, altered, 0, 0)
        with self.assertRaisesRegex(ValueError, "pool hits"):
            verify_period(self.sample, self.waves, 2, 4)

    def test_early_returns(self):
        # Extend Waves.tla's three-request example to eight. Return A before
        # checkout C, then check out the remaining five before any more returns.
        early = [dict(w, hits=w["hits"] + 1) for w in self.waves]
        with self.assertRaisesRegex(ValueError, "early return"):
            verify_period(self.sample, early, 0, 0)
        sample = dict(self.sample, build="pool", work="chunks_keep", wave_peak_kib=4000)
        waves = [dict(w, build="pool", work="chunks_keep", replaced=0, held=-1, returned=-1,
                      polls=0, held_kib=0) for w in early]
        self.assertEqual(verify_period(sample, waves, 0, 0), (2, 5))
        waves = [dict(w, idle=1, hits=7 + 8 * w["wave"]) for w in waves]
        self.assertEqual(verify_period(sample, waves, 0, 0), (1, 23))
        waves[0]["hits"] = 8
        with self.assertRaisesRegex(ValueError, "pool hits"):
            verify_period(sample, waves, 0, 0)

    def test_multiple_waves_flush_before_shutdown(self):
        def compare(builds, output, *, prepare, **options):
            (factory, _, _), _ = prepare("fixed_rotate", 0, "baseline", measure.PLAN["fixed_rotate"])
            traffic = factory(0, 0)
            for index in range(3):
                traffic.record(dict(wave=index))
                rows = list(read(output, "waves.csv"))
                self.assertEqual([r["wave"] for r in rows], list(range(index + 1)))

        with TemporaryDirectory() as folder, patch.object(measure, "payloads"), \
                patch.object(measure, "compare", compare):
            measure.main(None, None, Path(folder))


class Saved(TestCase):
    def test_comparisons(self):
        for held in (False, True):
            with self.subTest(held=held):
                folder = Path(__file__).parent / ("held" if held else ".")
                attempts, samples, waves = (list(read(folder, name))
                                            for name in ("attempts.csv", "samples.csv", "waves.csv"))
                trials = summarize(attempts, samples, waves, held)
                self.assertEqual((len(trials), len(samples), len(waves)), (16, 48, 144))
                if held:
                    self.assertEqual([r["hits"] for r in trials], [-1, 16, 16, -1] * 4)
                    self.assertEqual([r["early_waves"] for r in trials], [-1, 0, 0, -1] * 4)
                else:
                    self.assertTrue(any(r["early_waves"] > 0 for r in trials))
                with self.assertRaisesRegex(ValueError, "trial order"):
                    summarize(attempts, samples, waves, not held)
                with self.assertRaisesRegex(ValueError, "wave count"):
                    summarize(attempts, samples, waves[:-1], held)
                waves[0]["hits"] = 0
                with self.assertRaisesRegex(ValueError, "unexpected pool counters"):
                    summarize(attempts, samples, waves, held)

    def test_allocation_control(self):
        from .compare import records, compare, pairs
        root = Path(__file__).parent
        folder = root / "control"
        ordinary = records(root)
        control = records(folder, control=True)
        compare(ordinary, control)
        self.assertEqual([(a["start"], b["start"]) for a, b in pairs(control)], [(0, 1), (3, 2)] * 4)
        self.assertTrue(all(a["hits"] == 0 for a, _ in pairs(control)))
        control[1]["digest"] = control[0]["digest"]
        with self.assertRaisesRegex(ValueError, "pool binary changed"):
            compare(ordinary, control)
        attempts, samples, waves = (list(read(folder, name))
                                    for name in ("attempts.csv", "samples.csv", "waves.csv"))
        for key in ("idle", "hits"):
            corrupt = [dict(waves[0], **{key: 1}), *waves[1:]]
            with self.assertRaisesRegex(ValueError, "zero-slot retention"):
                summarize(attempts, samples, corrupt, control=True)
