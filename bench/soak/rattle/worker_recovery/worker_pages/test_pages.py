"""Challenge resumed offers, policy attribution, progress and recovery bounds."""
from unittest import TestCase

from . import replay, width


class Offers(TestCase):
    def setUp(self):
        self.rows = replay.gate.cold.records(replay.HERE / "handoff-trace.jsonl")
        self.pin = replay.PINS["handoff"]

    def test_identity(self):
        row = self.rows[1]
        with self.assertRaisesRegex(ValueError, "paused trial"):
            width.resume(row, replay.entry.PINS["handoff"], ("fixed", 16384))

    def test_credit_on_second_pause(self):
        row = self.rows[1]
        row["again"] = row["released"]
        with self.assertRaisesRegex(ValueError, "second paused charge"):
            width.resume(row, self.pin, ("fixed", 16384))

    def test_selected_cuts(self):
        points = [width.resume(row, self.pin, case)
                  for row, case in zip(self.rows, width.paused.CASES, strict=True)]
        self.assertEqual([i for i, point in enumerate(points) if point], [1, 2, 4, 5])
        for q, size, counts, offers in filter(None, points):
            self.assertIn(q, (size, width.paused.sizes.LIMIT))
            self.assertEqual(sum(counts), size - 32768)
            self.assertEqual(offers[0], 8192)

    def test_late_offer(self):
        # The marker, map, checksum and short local boundary still match
        # after inflating a later read. The decoded read model must notice.
        row = self.rows[1]
        good = width.resume(row, self.pin, ("fixed", 16384))
        next(pair for pair in row["reads"] if pair[0] == 65536)[0] += 1
        wrong = width.resume(row, self.pin, ("fixed", 16384))
        self.assertEqual(good[:-1], wrong[:-1])
        self.assertEqual(width.check([good, wrong]), [True, False])

    def test_only_counts_enter_the_model(self):
        row = self.rows[1]
        point = width.resume(row, self.pin, ("fixed", 16384))
        point[2][0] = True
        with self.assertRaisesRegex(ValueError, "read values"):
            width.check([point])


class Recovery(TestCase):
    def setUp(self):
        self.folder = replay.HERE / "first"
        self.order = replay.gate.cold.load(self.folder / "disable")
        self.flags = replay.gate.cold.records(self.folder / "disable.jsonl")

    def check(self):
        return replay.trials(self.order, self.flags, "disable", False,
                             replay.PINS, replay.pages.LAUNCHER)

    def test_listener_setting(self):
        for phase in ("start", "quiet"):
            for key, value in (("listener", 1), ("client", 0), ("launcher", "0" * 64)):
                row = next(r for r in self.flags if r["phase"] == phase and r["build"] == "handoff")
                before = row[key]
                row[key] = value
                with self.subTest(phase=phase, key=key), self.assertRaises(ValueError):
                    self.check()
                row[key] = before

    def test_resident_huge(self):
        cut = self.order[2][0]
        cut["groups"]["nh"]["AnonHugePages"] = 4
        with self.assertRaisesRegex(ValueError, "resident huge pages"):
            self.check()

    def test_counterexamples_unchanged(self):
        first = replay.gate.cold.load(replay.gate.cold.HERE / "first")
        self.assertEqual([replay.gate.cold.deficit(*point)
                          for point in replay.gate.cold.gaps(first[2][6:9])], [(12, 12), (2040, 0)])
        first = replay.gate.cold.load(replay.entry.HERE / "first")
        old = replay.entry.trials(first, replay.entry.PINS, False)[-1]
        self.assertEqual([old["driver_peak"], old["sampler_peak"], old["ceiling"]], [67396, 67512, 67224])

    def test_delivery(self):
        for key, value in (("driver_ns", 0), ("server_cpu_ns", 0), ("steady_min", 0), ("free", 0),
                           ("threads", 65), ("errors", 1), ("prefix_bytes", 7), ("free_during", 1)):
            row = next(r for r in self.order[1] if r["work"] == "partial" and r["build"] == "handoff")
            before = row[key]
            row[key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.check()
            row[key] = before

    def test_hidden_failure(self):
        row = next(r for r in self.order[0] if r["misses"])
        row["misses"] = 0
        with self.assertRaisesRegex(ValueError, "missing driver miss"):
            self.check()

    def test_both_peak_sources(self):
        for r in self.check():
            self.assertEqual(r["high"], max(r["driver_peak"], r["sampler_peak"]))
        self.order[0][-1]["over_peak"] ^= 1
        with self.assertRaisesRegex(ValueError, "lost sampled excess"):
            self.check()

    def test_nonatomic_snapshots(self):
        # A 4 KiB mapping change between status and smaps cannot
        # be distinguished from a change in the snapshot alone.
        before = self.check()[0]
        group = self.order[2][0]["groups"]["nh"]
        group["Rss"] += 4
        group["Size"] += 4
        after = self.check()[0]
        self.assertEqual(before["high"], after["high"])
        self.assertEqual(before["quiet_series"], after["quiet_series"])
        self.assertEqual(after["skew"][0], before["skew"][0] - 4)
        self.assertEqual(after["other_rss"][0], before["other_rss"][0] + 4)

    def test_page_step_and_remaining_growth(self):
        eligible = replay.gate.cold.load(self.folder / "inherit")
        flags = replay.gate.cold.records(self.folder / "inherit.jsonl")
        ordinary = replay.trials(eligible, flags, "inherit", False,
                                 replay.PINS, replay.pages.LAUNCHER)
        disabled = self.check()
        for block in ordinary, disabled:
            for row in block:
                self.assertEqual([h + r + s for h, r, s in zip(
                    row["huge"], row["other_rss"], row["skew"], strict=True)], row["quiet_series"])
        before, after = ordinary[-1], disabled[-1]
        self.assertEqual((before["work"], before["build"]), ("mixed", "handoff"))
        self.assertEqual(before["huge"], [0, 10240])
        self.assertEqual(before["other_rss"], [4500, 4360])
        self.assertEqual(before["new"], 0)
        self.assertEqual((before["needed"], before["residual"]), (9650, 0))
        self.assertEqual(after["huge"], [0, 0])
        self.assertEqual(after["other_rss"], [4268, 4928])
        self.assertEqual(after["new"], 6)
        self.assertEqual((after["needed"], after["residual"]), (234, 234))
        self.assertEqual((before["misses"], after["misses"]), (1, 1))
