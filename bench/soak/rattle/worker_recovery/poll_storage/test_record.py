"""Preserve clock, worker and order checks when the two builds differ only in storage."""
from copy import deepcopy
from unittest import TestCase

from . import probe, replay


class Storage(TestCase):
    def test_local_tokens(self):
        # Synthetic trace. A different first token gets the same
        # projection as long as equality within the thread is unchanged.
        rows = ["epoll_wait(0x8, 0xa, 0x1, 0xffffffff) = 0x1 <0.0100>",
                "epoll_wait(0x8, 0xb, 0x1, 0x1f4) = 0 <0.5008>",
                "munmap(0xc, 2097136) = 0 <0.0012>",
                "epoll_wait(0x8, 0xb, 0x1, 0xffffffff) = 0x1 <0.0100>"]
        expected = [[0, -1, 1], [1, 500, 0], ["unmap", 2097136], [1, -1, 1]]
        self.assertEqual(probe.reduce_waits(rows), expected)
        self.assertEqual(probe.reduce_waits([s.replace("0xa", "0xd") for s in rows]), expected)
        self.assertEqual(probe.worker(expected, True), 1)
        self.assertEqual(replay.code(expected), [0, 3, 2])

    def test_unchanged_address(self):
        events = [[0, -1, 1], [0, 500, 0], [0, -1, 1]]
        self.assertEqual(probe.worker(events, False), 1)
        with self.assertRaisesRegex(ValueError, "poll record"):
            probe.worker(events, True)

    def test_changed_address_after_expiry(self):
        for moved in (0, 2):
            with self.assertRaisesRegex(ValueError, "poll record"):
                probe.worker([[0, -1, 1], [1, 500, 0], [moved, -1, 1]], True)

    def test_repeated_timer(self):
        with self.assertRaisesRegex(ValueError, "repeated timer"):
            probe.worker([[0, -1, 1], [1, 500, 0], [1, 500, 1]], True)

    def test_unobserved_replacement(self):
        # A different allocation at the same location would be invisible.
        events = [[0, -1, 1], [1, 500, 0], ["unmap", 2097152], [1, -1, 1]]
        self.assertEqual(probe.worker(events, True), 1)

    def test_advice_is_not_residency(self):
        self.assertEqual(probe.reduce_waits(["madvise(0x1, 2097152, MADV_HUGEPAGE) = 0 <0.010>"]),
                         [["hg", 2097152]])
        self.assertEqual(probe.reduce_waits(["madvise(0x1, 2097152, MADV_HUGEPAGE) = -1 <0.010>"]), [])


class Native(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = replay.gate.cold.records(replay.HERE / "storage.jsonl")
        cls.first = replay.gate.cold.load(replay.HERE / "first")

    def test_swapped_builds(self):
        for row, arm in zip(self.rows, probe.ARMS, strict=True):
            probe.check(row, arm, replay.PINS[arm])
            with self.assertRaisesRegex(ValueError, "trace build"):
                probe.check(row, arm, replay.PINS["hold"])
            changed = "both" if arm == "hot" else "hot"
            with self.assertRaisesRegex(ValueError, "poll record"):
                probe.check(dict(row, arm=changed), changed, replay.PINS[arm])

    def test_quiet_stop(self):
        for row in self.rows:
            for ns in (0, 1_000_000_000):
                with self.assertRaisesRegex(ValueError, "half grace"):
                    probe.check(dict(row, stop_ns=ns), row["arm"], row["sha256"])

    def test_coverage(self):
        for i, order in enumerate(("first", "review")):
            rows = replay.gate.cold.load(replay.HERE / order)
            self.assertEqual(len(replay.gate.trials(rows, replay.PINS, i)), 8)
            with self.assertRaisesRegex(ValueError, "trial order"):
                replay.gate.trials(rows, replay.PINS, not i)
            with self.assertRaisesRegex(ValueError, "wrong builds"):
                replay.gate.trials(rows, replay.gate.PINS, i)

    def test_grants_and_progress(self):
        for key, changed in (("prefix_bytes", 7), ("free", 0), ("free_during", 1),
                             ("driver_ns", 0), ("steady_min", 0), ("errors", 1), ("threads", 65)):
            rows = deepcopy(self.first)
            next(r for r in rows[1] if r["work"] == "partial" and r["build"] == "hot")[key] = changed
            with self.subTest(field=key), self.assertRaises(ValueError):
                replay.gate.trials(rows, replay.PINS, False)

    def test_active_peak(self):
        rows = deepcopy(self.first)
        rows[0][0]["over_peak"] ^= 1
        with self.assertRaisesRegex(ValueError, "lost sampled excess"):
            replay.gate.trials(rows, replay.PINS, False)

    def test_record_retained_too_much(self):
        trials = replay.gate.trials(self.first, replay.PINS, False)
        record = next(t for t in trials if t["work"] == "fixed" and t["build"] == "hot")
        self.assertEqual((record["first"], record["later"]), (3440, 3960))
        self.assertEqual((record["needed"], record["residual"]), (176, 176))
        self.assertEqual(record["nh_delta"], 520)
        rows = deepcopy(self.first)
        next(a for a in rows[0] if a["work"] == "fixed" and a["build"] == "hot")["misses"] = 0
        with self.assertRaisesRegex(ValueError, "missing driver miss"):
            replay.gate.trials(rows, replay.PINS, False)

    def test_same_reader_count_does_not_bound_rss(self):
        stack, record = [t for t in replay.gate.trials(self.first, replay.PINS, False)
                         if t["work"] == "mixed"]
        self.assertEqual(stack["readers"], record["readers"])
        self.assertEqual(record["first"] - stack["first"], 1788)
        self.assertEqual(record["misses"], 0)
        self.assertGreater(record["later"], stack["later"])

    def test_huge_page_gap_on_review(self):
        rows = replay.gate.cold.load(replay.HERE / "review")
        record, stack = [t for t in replay.gate.trials(rows, replay.PINS, True)
                         if t["work"] == "mixed"]
        self.assertEqual((stack["new"], record["new"]), (0, 0))
        self.assertEqual((stack["needed"], stack["residual"]), (1594, 0))
        self.assertEqual((record["needed"], record["residual"]), (0, 0))
        self.assertEqual(stack["nh_delta"], 32)
        self.assertEqual(record["nh_delta"], 172)
