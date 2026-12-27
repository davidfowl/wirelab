"""Guard transfer, credit and cold verdict evidence for the post-#339 comparison."""
from copy import deepcopy
from unittest import TestCase

from . import control, paused, replay


def records(name):
    return replay.gate.cold.records(replay.HERE / f"{name}.jsonl")


class Pauses(TestCase):
    def setUp(self):
        self.row = records("previous-trace")[1]
        self.case = ("fixed", 16384)

    def check(self, row):
        return paused.check(row, "previous", replay.gate.cold.PINS["both"], self.case)

    def test_previous_no_mapped_prefix(self):
        self.assertEqual(self.check(self.row), [])
        row = deepcopy(self.row)
        header, prefix, *_ = paused.request(*self.case)
        row["maps"][2:2] = [[len(header) + len(prefix), "mmap", paused.UNIT, 0]]
        with self.assertRaisesRegex(ValueError, "park mapping"):
            self.check(row)

    def test_partial_credit(self):
        for field in ("held", "again", "released"):
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "charge"):
                self.check(dict(self.row, **{field: 0}))

    def test_marker_missing(self):
        row = deepcopy(self.row)
        row["reads"].remove([8192, len(paused.credit.FREE)])
        with self.assertRaisesRegex(ValueError, "pause or successor"):
            self.check(row)

    def test_early_direct_read(self):
        row = deepcopy(self.row)
        i = row["reads"].index([8192, len(paused.credit.FREE)])
        row["reads"][i+1][0] = 32768
        with self.assertRaisesRegex(ValueError, "direct crossing"):
            self.check(row)

    def test_offer_width_is_ambiguous(self):
        # At the second marker the next refill could cross 32 KiB.
        # The default read width alone cannot identify the source call.
        row = deepcopy(self.row)
        i = max(i for i, (_, n) in enumerate(row["reads"][:-1]) if n == len(paused.credit.FREE))
        self.assertEqual(row["reads"][i+1][0], 8192)
        self.check(row)
        row["reads"][i+1][0] = 16384
        with self.assertRaisesRegex(ValueError, "direct crossing"):
            self.check(row)

    def test_shipping_endpoint(self):
        row, = records("shipping-waits")
        for field, value in [("stop_ns", 1_000_000_000), ("waits", []), ("arm", "handoff")]:
            with self.subTest(field=field), self.assertRaises(ValueError):
                control.check(dict(row, **{field: value}), "shipping", replay.PINS["shipping"])

    def test_swapped_trace(self):
        digest = replay.PINS["shipping"]
        for row, case in zip(records("shipping-trace"), paused.CASES, strict=True):
            self.assertEqual(paused.check(row, "shipping", digest, case), [])
            with self.assertRaisesRegex(ValueError, "paused trial"):
                paused.check(row, "previous", digest, case)


class Handoff(TestCase):
    def setUp(self):
        self.row = records("handoff-trace")[1]
        self.case = ("fixed", 16384)

    def check(self, row):
        return paused.check(row, "handoff", replay.PINS["handoff"], self.case)

    def test_one_mapping_at_two_pauses(self):
        at, = self.check(self.row)
        self.assertEqual(at, sum(map(len, paused.request(*self.case)[:2])))
        row = deepcopy(self.row)
        move = [at, "mmap", paused.UNIT, 0]
        index = row["maps"].index(move)
        row["maps"].remove(move)
        with self.assertRaisesRegex(ValueError, "park mapping"):
            self.check(row)
        row["maps"][index:index] = [move, move]
        with self.assertRaisesRegex(ValueError, "park mapping"):
            self.check(row)

    def test_unrelated_mapping_is_invisible(self):
        # A mapping for a different purpose with exactly this offset
        # and size produces the same evidence.
        at, = self.check(self.row)
        row = deepcopy(self.row)
        index = row["maps"].index([at, "mmap", paused.UNIT, 0])
        row["maps"].insert(index, [at, "mmap", 2104, 0])
        self.assertEqual(self.check(row), [at])

    def test_late_unmap_keeps_rejection(self):
        row, = records("handoff-exit")
        replay.rejected(row, replay.PINS["handoff"])
        # Controlled deletion of the last event is enough to lose this failure.
        row["waits"][1][1].pop()
        control.check(row, "handoff", replay.PINS["handoff"])
        with self.assertRaisesRegex(ValueError, "lost timer rejection"):
            replay.rejected(row, replay.PINS["handoff"])

    def test_timer_build(self):
        row, = records("handoff-waits")
        control.check(row, "handoff", replay.PINS["handoff"])
        row["waits"][0][0][0][1] = 500
        with self.assertRaisesRegex(ValueError, "wait endpoints"):
            control.check(row, "handoff", replay.PINS["handoff"])


class Cold(TestCase):
    def setUp(self):
        self.first = replay.gate.cold.load(replay.HERE / "first")

    def test_reverse_order(self):
        for reverse, folder in enumerate(("first", "review")):
            rows = replay.gate.cold.load(replay.HERE / folder)
            self.assertEqual(len(replay.trials(rows, replay.PINS, reverse)), 8)
            with self.assertRaisesRegex(ValueError, "trial order"):
                replay.trials(rows, replay.PINS, not reverse)

    def test_peaks(self):
        self.first[0][0]["over_peak"] ^= 1
        with self.assertRaisesRegex(ValueError, "lost sampled excess"):
            replay.trials(self.first, replay.PINS, False)

    def test_unchanged_progress(self):
        for key, value in [("free", 0), ("free_during", 1), ("prefix_bytes", 7), ("driver_ns", 0),
                           ("steady_min", 0), ("errors", 1), ("threads", 67)]:
            rows = deepcopy(self.first)
            next(r for r in rows[1] if r["work"] == "partial" and r["build"] == "handoff")[key] = value
            with self.subTest(field=key), self.assertRaises(ValueError):
                replay.trials(rows, replay.PINS, False)

    def test_two_peak_sources(self):
        ordinary, handoff = [r for r in replay.trials(self.first, replay.PINS, False)
                             if r["work"] == "mixed"]
        self.assertEqual((ordinary["driver_peak"], ordinary["sampler_peak"], ordinary["ceiling"]),
                         (93204, 93200, 67136))
        self.assertEqual((handoff["driver_peak"], handoff["sampler_peak"], handoff["ceiling"]),
                         (67396, 67512, 67224))
        self.assertEqual((handoff["misses"], handoff["over"]), (2, 1))
        self.first[0][-1]["misses"] -= 1
        with self.assertRaisesRegex(ValueError, "missing driver miss"):
            replay.trials(self.first, replay.PINS, False)

    def test_active_rate_excludes_settlement(self):
        last = replay.trials(self.first, replay.PINS, False)[-1]
        self.assertEqual(last["active_ns"], 8547455120 + 6251152547)
        self.assertEqual(last["active_rate"], 926.0)
        self.assertEqual((last["active_us"], last["cpu_us"]), (1012.9, 1021.0))
        self.assertEqual((last["new"], last["huge"], last["needed"]), (0, [0, 10240], 9193))
