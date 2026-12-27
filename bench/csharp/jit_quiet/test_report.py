import unittest

from .report import ALL, COUNTERS, HERE, check_single, load, quiet, validate


class Replay(unittest.TestCase):
    def setUp(self):
        self.rows = load(HERE / "trials.jsonl")
        self.first, self.second, self.third, self.last = self.rows[0]["windows"]

    def test_complete(self):
        self.assertEqual(len(validate(self.rows)), 2)

    def test_never_drop_a_window(self):
        self.rows[0]["windows"].pop()
        with self.assertRaisesRegex(ValueError, "schedule"):
            validate(self.rows)

    def test_one_positive_delta_vetoes_quiet(self):
        for field in COUNTERS:
            probe = {"first": dict.fromkeys(ALL, 10), "last": dict.fromkeys(ALL, 10)}
            self.assertTrue(quiet(probe))
            probe["last"][field] += 1
            self.assertFalse(quiet(probe))

    def test_lost_control(self):
        self.rows[0]["control"]["local"] = self.last["last"]["local"]
        with self.assertRaisesRegex(ValueError, "positive control"):
            validate(self.rows)

    def test_mismatched_host_even_if_all_changed(self):
        for r in self.rows:
            r["ids"]["Store.dll"] = "a" * 64
        with self.assertRaisesRegex(ValueError, "host identities"):
            validate(self.rows)

    def test_single_tier(self):
        single = load(HERE / "single.jsonl")
        windows = check_single(self.rows, single)
        self.assertEqual([quiet(w) for w in windows], [False, True, True, True])
        with self.assertRaisesRegex(ValueError, "unexpected tier override"):
            validate(single + self.rows[1:])
        single[0].pop("DOTNET_TieredCompilation")
        with self.assertRaisesRegex(ValueError, "missing tier override"):
            check_single(self.rows, single)

    def test_observer_changed(self):
        self.rows[-1]["hook"] = "b" * 64
        with self.assertRaisesRegex(ValueError, "hook"):
            validate(self.rows)

    def test_counter_reset(self):
        self.first["last"]["ticks"] = self.first["first"]["ticks"] - 1
        with self.assertRaisesRegex(ValueError, "regression"):
            validate(self.rows)

    def test_short_idle(self):
        self.third["first"]["before"] = self.second["last"]["after"] + 999999999
        with self.assertRaisesRegex(ValueError, "idle"):
            validate(self.rows)

    def test_does_not_cover_driver_clock(self):
        self.last["last"]["before"] = self.last["first"]["after"] + self.last["wall_ns"] - 1
        with self.assertRaisesRegex(ValueError, "coverage"):
            validate(self.rows)

    def test_includes_cpu_across_idle(self):
        self.third["lifetime_ns"] = self.second["lifetime_ns"] + self.third["server"]["cpu_ns"]
        with self.assertRaisesRegex(ValueError, "outside"):
            validate(self.rows)

    def test_client_wait_missing(self):
        self.last["client"]["wait_ns"].clear()
        with self.assertRaisesRegex(ValueError, "scheduling groups"):
            validate(self.rows)

    def test_only_deltas_are_interpreted(self):
        # A constant shift of a counter survives. This cannot authenticate a log.
        for w in self.rows[0]["windows"]:
            for sample in ("first", "last"):
                w[sample]["il"] += 1
        self.rows[0]["control"]["il"] += 1
        validate(self.rows)
