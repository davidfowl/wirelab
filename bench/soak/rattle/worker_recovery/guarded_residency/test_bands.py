"""Negative controls for the quiet observer and the original independent limits."""
from pathlib import Path
from struct import pack
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from . import bands, capture, replay, source


class Observer(TestCase):
    def test_scope(self):
        with TemporaryDirectory() as tmp:
            source.prepare(Path(tmp))

    def test_present_only(self):
        absent, present = (1 << 63) - 1, 1 << 63
        for high in range(65):
            values = [absent] * 65
            values[64 - high] = values[-1] = present
            self.assertEqual(bands.mask(pack("<65Q", *values)), 1 | (1 << high))
        for raw in (bytes(519), bytes(520)):
            with self.assertRaises(ValueError):
                bands.mask(raw)

    def test_coverage(self):
        frames = [100 * i for i in range(1, 65)]
        tasks = [(str(i), "0") for i in range(65)]
        region = "00001000-02000000 rw-p"

        def read(path):
            if path.name == "maps":
                return region
            i = int(path.parent.name)
            return f"232 0 0 0 0 0 0 {frames[i]:x}000 0" if i < len(frames) else "202"

        with patch.object(Path, "read_text", read):
            self.assertEqual(list(bands.windows(Path("."), tasks).values()), frames)
            region = "00030000-02000000 rw-p"
            with self.assertRaisesRegex(ValueError, "mapping"):
                bands.windows(Path("."), tasks)
            frames[-1] -= 36
            with self.assertRaisesRegex(ValueError, "overlapping"):
                bands.windows(Path("."), tasks)
            frames.pop()
            with self.assertRaisesRegex(ValueError, "polling"):
                bands.windows(Path("."), tasks)

    def test_reobserve_only_the_poll(self):
        busy = bands.PollBusy("busy")
        with patch.object(bands, "sample", side_effect=[busy, ({}, [])]):
            self.assertEqual(bands.observe(1, {})[-1], 2)
        with patch.object(bands, "sample", side_effect=busy) as sample:
            with self.assertRaises(bands.PollBusy):
                bands.observe(1, {})
            self.assertEqual(sample.call_count, 4)
        with patch.object(bands, "sample", side_effect=ValueError()) as sample:
            with self.assertRaises(ValueError):
                bands.observe(1, {})
            sample.assert_called_once()

    def test_changes(self):
        old = dict(bands=[None, 1, 3, 1], tasks=[[0], [0], [10], [20]])
        new = dict(bands=[None, 3, 5, 7], tasks=[[0], [1], [11], [20]])
        self.assertEqual(replay.delta(old, new), (4, 1, 1, 1))
        new["bands"][:2] = [3, None]
        with self.assertRaisesRegex(ValueError, "worker changed"):
            replay.delta(old, new)

    def test_mask_and_clock(self):
        cut = dict(tasks=[[0, 0, 0]] * 64 + [[1, 0, 0]])
        point = dict(**cut, ns=1, attempts=1, bands=[None] + [1] * 64)
        replay.validate(point, cut)
        for value in (None, 0, True, 2, 2**65 + 1):
            with self.assertRaises(ValueError):
                replay.validate(dict(point, bands=[None, value] + [1] * 63), cut)
        for bad in (dict(ns=0), dict(attempts=5), dict(tasks=[]), dict(bands=[1]*64 + [None])):
            with self.assertRaises(ValueError):
                replay.validate(point | bad, cut)

    def test_boundary(self):
        row = dict(work="equal", build="guarded", quiet_series=[1000, 1104, 1105])
        tasks = [[0, 0, 0]] * 65
        cuts = [dict(work="equal", build="guarded", quiet_kib=q, period=i, tasks=tasks)
                for i, q in enumerate(row["quiet_series"])]
        obs = [dict(tasks=tasks, ns=1, attempts=1, bands=[None, value] + [1]*63) for value in (1, 3, 3)]
        replay.project([row], cuts, iter(obs))
        self.assertEqual(row["residual_kib"], [0, 1])
        replay.prove([row])
        with self.assertRaisesRegex(ValueError, "quiet order"):
            replay.project([row], cuts, iter(obs[:2]))


class Verdict(TestCase):
    def test_original_limits(self):
        hashes = capture.pins()
        path = capture.HERE / "first/equal"
        with patch.object(replay.previous, "ARMS", capture.ARMS):
            for index, change in ((0, {"sha256": hashes["guarded"]}),
                                  (1, {"steady_min": 0}), (1, {"free": 0}),
                                  (1, {"driver_ns": 0}), (1, {"server_cpu_ns": 0})):
                order, _ = replay.previous.block(path, "equal", False, hashes)
                order[index][0].update(change)
                with patch.object(replay.prior, "load", return_value=order), self.assertRaises(ValueError):
                    replay.previous.block(path, "equal", False, hashes)

    def test_initial_rejections(self):
        # 08350e71 made one observation attempt per cut. The first run
        # stopped early. The reverse completed but had traffic errors.
        hashes = capture.pins()
        with (patch.object(replay.previous, "ARMS", capture.ARMS),
              patch.object(replay.previous, "COLD", capture.ARMS)):
            for series, reverse in (("first", False), ("review", True)):
                folder = capture.HERE / "initial" / series
                obs = replay.prior.records(folder / "bands.jsonl")
                self.assertEqual(len(obs), 28 if reverse else 10)
                self.assertTrue(all("attempts" not in sample for sample in obs))
                readings = iter(dict(s, attempts=1) for s in obs)
                order, rows = replay.previous.block(folder / "equal", "equal", reverse, hashes)
                replay.project(rows, order[2], readings)
                self.assertTrue(all(replay.prior.failed(row) for row in rows))
                replay.prove(rows)
                path = folder / "cold"
                attempts, samples, cuts = replay.prior.load(path / "inherit")
                for cut, reading in zip(cuts, readings, strict=True):
                    replay.validate(reading, cut)
                if reverse:
                    self.assertEqual((samples[-1]["build"], samples[-1]["work"],
                                      samples[-1]["period"], samples[-1]["errors"]),
                                     ("shipping", "mixed", 1, 5))
                    self.assertEqual((attempts[-1]["misses"], attempts[-1]["over_peak"]), (5, 1))
                    with self.assertRaisesRegex(ValueError, "progress or errors"):
                        replay.previous.block(path, "cold", True, hashes)
                else:
                    self.assertEqual((len(attempts), len(samples), len(cuts)), (1, 4, 4))
                    with self.assertRaises(ValueError):
                        replay.previous.block(path, "cold", False, hashes)
