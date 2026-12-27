"""Keep the failed comparisons and challenge the new first reservation."""
from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch

from . import check, probe, replay


class Quiet(TestCase):
    @classmethod
    def setUpClass(cls):
        root = replay.HERE / "reverse"
        cls.block = replay.cold.load(root / "one")
        cls.snapshots = replay.cold.records(root / "one.jsonl")

    def test_failing_controls_remain(self):
        for name in ("review", "repeat"):
            attempts, rows, _ = replay.prior.failed_block(name)
            self.assertEqual(len(attempts), 8)
            self.assertTrue(any(row["errors"] for row in rows if row["work"] == "mixed"))

    def test_clean_but_over(self):
        results, workers = replay.pair(self.block, self.snapshots, "one", True)
        self.assertEqual([r["misses"] for r in results], [1, 2])
        self.assertEqual([r["over"] for r in results], [0, 1])
        self.assertEqual(len(workers), 2)

    def test_progress(self):
        for key, value in (("driver_ns", 0), ("errors", 1), ("steady_min", 0),
                           ("free", 0), ("sockets", 1), ("slowest_ms", 2001)):
            with self.subTest(field=key), self.assertRaises(ValueError):
                block = deepcopy(self.block)
                block[1][0][key] = value
                replay.pair(block, self.snapshots, "one", True)

    def test_lost_failures(self):
        for key in ("misses", "over_peak"):
            with self.subTest(field=key), self.assertRaises(ValueError):
                block = deepcopy(self.block)
                block[0][1][key] = 0
                replay.pair(block, self.snapshots, "one", True)

    def test_added_return(self):
        rows = deepcopy(self.snapshots)
        rows[0]["workers"][0][4:6] = [1, 1]
        with self.assertRaises(ValueError):
            replay.pair(self.block, rows, "one", True)


class Early(TestCase):
    def test_direct(self):
        def span(n, offer):
            return 8192, 55, 4194304, 55 + n, offer, 1

        with patch.object(probe.old, "LOCAL", probe.LOCAL):
            for bound in (probe.LOCAL, probe.EARLY, probe.old.STAGE):
                exact = span(bound - 16384, 16384)
                probe.offers([exact], "fixed")
                with self.subTest(bound=bound), self.assertRaisesRegex(ValueError, "direct crossing"):
                    probe.offers([span(bound - 16383, 16384)], "fixed")
                # The default-width refill is indistinguishable.
                probe.offers([span(bound, 8192)], "fixed")

    def test_fixed_and_chunks(self):
        short = [(8192, 55, 65536, 55 + 12000, 16384, 4096)]
        with patch.object(probe.old, "LOCAL", probe.LOCAL):
            probe.offers(short, "fixed")
            with self.assertRaisesRegex(ValueError, "direct crossing"):
                probe.offers(short, "chunk")

    def test_real_crossings(self):
        # Retain the old behavior as a negative control for the
        # additional offer bound, independent of mapping identity.
        with patch.object(probe.old, "STEPS", probe.STEPS):
            plans = list(probe.old.plans())
        rows = replay.cold.records(check.HERE / "both.jsonl")
        for row, plan in zip(rows, plans, strict=True):
            spans = list(probe.old.replay.projection(8192, row["reads"], plan))
            kind = plan[0][0]
            probe.old.offers(spans, kind)
            if kind != "many":
                with self.subTest(kind=kind), self.assertRaisesRegex(ValueError, "intermediate"):
                    probe.offers(spans, kind)

    def test_wrong_first_map(self):
        with patch.object(probe.old, "STEPS", probe.STEPS):
            plans = list(probe.old.plans())
        for arm, wrong in (("both", probe.LOCAL), ("early", probe.old.LOCAL)):
            rows = replay.cold.records(check.HERE / f"{arm}.jsonl")
            for row, plan in zip(rows, plans, strict=True):
                mode = plan[0][0]
                with patch.object(probe.old, "LOCAL", wrong), self.subTest(arm=arm, mode=mode):
                    with self.assertRaisesRegex(ValueError, "first stage"):
                        probe.old.shared(row["maps"], probe.old.interval(plan, wrong),
                                         probe.old.interval(plan, probe.old.STAGE))

    def test_orders(self):
        for reverse, name in enumerate(("first", "review")):
            order = replay.cold.load(check.HERE / name)
            self.assertEqual(len(check.trials(order, check.PINS, reverse)), 8)
            with self.assertRaisesRegex(ValueError, "trial order"):
                check.trials(order, check.PINS, not reverse)

    def test_middle_sample(self):
        order = replay.cold.load(check.HERE / "first")
        rows = check.trials(order, check.PINS, False)
        result = next(r for r in rows if r["work"] == "partial" and r["build"] == "early")
        self.assertEqual((result["first"], result["later"], result["quiet"]), (2296, 2612, 2504))
        self.assertEqual((result["needed"], result["residual"]), (87, 87))
        # The last reading alone would pass. Do not discard the middle.
        attempt = next(r for r in order[0] if r["work"] == "partial" and r["build"] == "early")
        attempt["misses"] = 0
        with self.assertRaisesRegex(ValueError, "missing driver miss"):
            check.trials(order, check.PINS, False)

    def test_partial_holds(self):
        for key, value in (("prefix_bytes", 7), ("free_during", 1), ("paused_kib", 0)):
            order = replay.cold.load(check.HERE / "first")
            next(r for r in order[1] if r["work"] == "partial")[key] = value
            with self.subTest(field=key), self.assertRaisesRegex(ValueError, "partial"):
                check.trials(order, check.PINS, False)

    def test_virtual_changes(self):
        # This signature describes the recorded Linux samples only.
        # Compare every later reading directly to the first quiet cut.
        shifts = []
        for name in ("first", "review"):
            for cut in replay.cold.records(check.HERE / name / "quiet.jsonl"):
                readers = sum(task[0] > 0 for task in cut["tasks"])
                virtual = cut["groups"]["nh"]["Size"]
                if not cut["period"]:
                    initial, size = readers, virtual
                    continue
                delta, growth = readers - initial, virtual - size
                self.assertNotEqual(growth, 2052 * delta)
                shifts.append(growth - 4 * delta)
        self.assertEqual(len(shifts), 28)
        self.assertTrue(all(x % 2048 == 0 for x in shifts))
        # One extra page breaks the signature. A whole unit would pass.
        self.assertNotEqual((shifts[0] + 4) % 2048, 0)
        self.assertEqual((shifts[0] + 2048) % 2048, 0)
