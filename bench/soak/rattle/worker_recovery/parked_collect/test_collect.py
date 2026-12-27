"""Retain capacity, mapping and load counterexamples for #257."""
from copy import deepcopy
import json
from unittest import TestCase

from . import check, maps
from ..report import read


class Mapping(TestCase):
    def test_ordinary_is_a_negative_control(self):
        with (maps.HERE / "ordinary.jsonl").open() as stream:
            for kind, row in zip(maps.KINDS, map(json.loads, stream), strict=True):
                plan = maps.cases(kind)
                with self.subTest(kind=kind), self.assertRaisesRegex(ValueError, "before crossing"):
                    maps.summary(row["maps"], maps.first_crossing(plan), charged=True)
                if kind != "many":
                    spans = maps.replay.projection(8192, row["reads"], plan)
                    with self.assertRaisesRegex(ValueError, "direct first crossing"):
                        maps.direct(spans)

    def test_offsets(self):
        events = [[0, "mmap", 524288, 0], [8192, "mremap", 524288, 1048576]]
        spans = [[8192, 0, 0, 0, 8192, 8192]]
        maps.check(events, spans)
        for index, value in ((0, 8191), (1, "read"), (2, 0), (3, 0)):
            altered = deepcopy(events)
            altered[1][index] = value
            with self.subTest(index=index), self.assertRaises(ValueError):
                maps.check(altered, spans)

    def test_boundary_offer(self):
        def span(offer, start):
            return (8192, 55, 4194304, 55 + start, offer, 1)

        maps.direct([span(65536, 258048 - 65536), span(65536, 258049)])
        with self.assertRaisesRegex(ValueError, "direct first crossing"):
            maps.direct([span(65536, 258048 - 65535)])
        # An ordinary refill and a direct offer of the same width
        # are indistinguishable on the socket.
        maps.direct([span(8192, 258048)])

    def test_visible_remap_and_blind_spot(self):
        first = [128, "mmap", 4718592, 0]
        with self.assertRaisesRegex(ValueError, "before crossing"):
            maps.summary([[127, *first[1:]]], 128, charged=True)
        with self.assertRaisesRegex(ValueError, "intermediate remap"):
            maps.summary([first, [128, "mremap", 4718592, 8388608]], 128, charged=True)
        # The summary alone cannot tell whether a second map was
        # another object. It cannot infer decoded length from wire offsets.
        self.assertEqual(len(maps.summary([first, first], 128, charged=True)), 2)


class Traffic(TestCase):
    @classmethod
    def setUpClass(cls):
        work = maps.HERE / "work"
        cls.attempts = list(read(work, "attempts.csv"))
        cls.samples = list(read(work, "samples.csv"))
        cls.pins = {r["build"]: r["sha256"] for r in cls.attempts}

    def test_independent_capture(self):
        folder = maps.HERE / "review"
        for arm in maps.ARMS:
            pin = maps.verify(folder / f"{arm}.jsonl", charged=(arm == "charged"))
            self.assertEqual(pin, self.pins[arm])
        check.grants(folder, self.pins)

    def test_driver_and_grant(self):
        self.assertEqual(len(check.trials(self.attempts, self.samples, self.pins)), 12)
        for field, value in (("driver_ns", 0), ("threads", 9), ("steady_min", 0),
                             ("free", 0), ("prefix_bytes", 7), ("free_during", 1)):
            rows = deepcopy(self.samples)
            next(r for r in rows if r["work"] == "partial")[field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                check.trials(self.attempts, rows, self.pins)

    def test_peak(self):
        attempts = deepcopy(self.attempts)
        attempts[0]["over_peak"] ^= 1
        with self.assertRaisesRegex(ValueError, "lost sampled excess"):
            check.trials(attempts, self.samples, self.pins)

    def test_digest(self):
        with self.assertRaisesRegex(ValueError, "changed executable"):
            check.trials(self.attempts, self.samples, dict(zip(maps.ARMS, reversed(self.pins.values()))))
