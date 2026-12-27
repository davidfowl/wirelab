"""Mutate read offers, not the stream length, and retain the original cold gates."""
from copy import deepcopy
from unittest import TestCase

from . import replay


class Read(TestCase):
    def test_shared_reservation(self):
        # This fixed upload fits a direct socket offer but the offer
        # crosses the large grant's first staging boundary by one.
        n = 300000
        wire, expected, head = replay.probe.pair("fixed", n, {n: 0})
        cases = [("fixed", n, wire, expected, head)]
        reads = [[4096, head]] + [[4096, 4096] for _ in range(4)]
        reads.append([16384, 1])
        left = len(wire) - head - 16385
        while left:
            reads.append([4096, min(4096, left)])
            left -= reads[-1][1]
        rows = [("fixed", n, reads)]
        replay.reader(4096, rows, cases)
        reads[5][0] += 1
        self.assertEqual(len(list(replay.visit.projection(4096, rows, cases))), len(reads))
        with self.assertRaisesRegex(ValueError, "direct crossing"):
            replay.reader(4096, rows, cases)

    def test_old_unstaged_readers(self):
        cases = replay.probe.exchanges()
        for arm, width in replay.probe.ARMS.items():
            _, rows = replay.visit.records(replay.probe.HERE, arm)
            rejected = []
            for row, case in zip(rows, cases, strict=True):
                try:
                    replay.reader(width, [row], [case])
                except ValueError as exc:
                    self.assertEqual(str(exc), "direct crossing")
                    rejected.append(tuple(row[:2]))
            self.assertEqual(rejected, [
                ("fixed", 258049), ("fixed", 4194304),
                ("chunk", 65536), ("chunk", 258049), ("chunk", 4194304),
            ])

    def test_read_identity(self):
        cases = replay.probe.exchanges()
        for arm, wrong in (("eight", 4096), ("four", 8192)):
            _, rows = replay.visit.records(replay.HERE, arm)
            with self.subTest(arm=arm), self.assertRaises(ValueError):
                replay.reader(wrong, rows, cases)

    def test_lost_successor(self):
        cases = replay.probe.exchanges()
        _, rows = replay.visit.records(replay.HERE, "four")
        rows[0][2].pop()
        with self.assertRaisesRegex(ValueError, "incomplete pair"):
            replay.reader(4096, rows, cases)

    def test_same_width_blind_spot(self):
        # A refill and an 8192-byte direct read can have identical widths.
        span = 8192, 50, 4194304, 50 + 30000, 8192, 1
        replay.stage.offers([span], "fixed")
        with self.assertRaisesRegex(ValueError, "direct crossing"):
            replay.stage.offers([(4096, *span[1:])], "fixed")


class Cold(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.order = replay.cold.load(replay.HERE / "first")

    def test_order(self):
        for reverse, name in enumerate(("first", "review")):
            order = replay.cold.load(replay.HERE / name)
            rows = replay.trials(order, replay.PINS, reverse)
            self.assertEqual(len(rows), 8)
            with self.assertRaisesRegex(ValueError, "trial order"):
                replay.trials(order, replay.PINS, not reverse)

    def test_identity(self):
        with self.assertRaisesRegex(ValueError, "wrong builds"):
            replay.trials(self.order, dict(replay.PINS, four="0" * 64), False)

    def test_credit_and_progress(self):
        for key, value in (("prefix_bytes", 7), ("free_during", 1), ("free", 0),
                           ("driver_ns", 0), ("steady_min", 0), ("threads", 65),
                           ("errors", 1), ("slowest_ms", 2001)):
            order = deepcopy(self.order)
            next(r for r in order[1] if r["work"] == "partial")[key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                replay.trials(order, replay.PINS, False)

    def test_peak(self):
        order = deepcopy(self.order)
        order[0][0]["over_peak"] ^= 1
        with self.assertRaisesRegex(ValueError, "lost sampled excess"):
            replay.trials(order, replay.PINS, False)

    def test_growth_despite_fewer_new_readers(self):
        results = replay.trials(self.order, replay.PINS, False)
        rows = [r for r in results if r["work"] == "fixed"]
        self.assertEqual([(r["new"], r["needed"], r["residual"]) for r in rows],
                         [(11, 114, 114), (5, 168, 168)])
        order = deepcopy(self.order)
        order[0][1]["misses"] = 0
        with self.assertRaisesRegex(ValueError, "missing driver miss"):
            replay.trials(order, replay.PINS, False)
