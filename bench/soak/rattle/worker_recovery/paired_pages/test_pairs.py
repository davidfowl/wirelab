"""Challenge recorded policies, costs, comparisons and retained failures."""
from unittest import TestCase

from ..burst.replay import verify
from . import replay


def read(mode):
    path = replay.HERE / "first"
    return replay.load(path / mode), replay.records(path / f"{mode}.jsonl")


def trials(mode):
    return replay.block(*read(mode), mode, False)


class Paired(TestCase):
    def test_endpoints(self):
        # Same huge-page reading at both endpoints. Removing it
        # changes a pass to a miss even though later RSS is smaller.
        self.assertEqual(replay.balance((3000, 3250, 2048, 2048, 1024, 1080)),
                         (-500, 1548, -2012, -464))
        self.assertEqual(replay.balance((100, 110, 0, 0, 200, 220)), (0, 0, 0, 0))

    def test_one_policy_change(self):
        for field, value in (("client", 0), ("listener", 1), ("phase", "quiet"),
                             ("launcher", replay.PINS["port"])):
            order, flags = read("disable")
            flags[0][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                replay.block(order, flags, "disable", False)

    def test_changed_executables(self):
        order, flags = read("inherit")
        for trial in order[0]:
            if trial["build"] == "port":
                trial["sha256"] = "a"*64
        with self.assertRaisesRegex(ValueError, "wrong builds"):
            replay.block(order, flags, "inherit", False)

    def test_inconsistent_samples(self):
        for field, value in (("gap_ns", 1), ("samples", 2),
                             ("rss_ns", 0), ("rollup_ns", 0)):
            order, flags = read("inherit")
            order[1][0][field] = value
            # The existing gate verifies individual bounds only.
            verify(order[1][:3], order[0][0], work_plan=replay.gate.cold.PLAN)
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "sampler coverage|peak time"):
                replay.block(order, flags, "inherit", False)

    def test_driver_wait_is_not_service(self):
        order, flags = read("inherit")
        sample = order[1][0]
        sample["queued_ns"] = sample["active_ns"]
        # A nonnegative run-queue delay alone passes the historical check.
        replay.gate.cold.check(sample)
        with self.assertRaisesRegex(ValueError, "driver outside"):
            replay.block(order, flags, "inherit", False)

    def test_client_includes_sampler(self):
        order, flags = read("inherit")
        sample = order[1][0]
        sample["client_cpu_ns"] = sample["observer_cpu_ns"]
        with self.assertRaisesRegex(ValueError, "missing client CPU"):
            replay.block(order, flags, "inherit", False)

    def test_progress_and_resources(self):
        for key in ("free", "driver_ns", "server_cpu_ns", "steady_min", "quiet_kib"):
            order, flags = read("disable")
            order[1][-1][key] = 0
            with self.subTest(key=key), self.assertRaises(ValueError):
                replay.block(order, flags, "disable", False)

    def test_erase_one_miss(self):
        order, flags = read("inherit")
        mixed = next(r for r in order[0] if r["work"] == "mixed" and r["build"] == "port")
        mixed["misses"] = 0
        with self.assertRaisesRegex(ValueError, "missing driver miss"):
            replay.block(order, flags, "inherit", False)

    def test_swap_policies(self):
        blocks = {m: trials(m) for m in replay.pages.MODES}
        statuses = replay.records(replay.HERE / "first/order.jsonl")
        with self.assertRaisesRegex(ValueError, "capture verdict or order"):
            replay.outcomes("first", False, statuses[::-1], blocks)
        statuses[0]["status"] = 0
        with self.assertRaisesRegex(ValueError, "capture verdict or order"):
            replay.outcomes("first", False, statuses, blocks)

    def test_control_is_not_subtraction(self):
        rows = [dict(series="first", **r) for m in replay.pages.MODES for r in trials(m)]
        points = dict(replay.pair(rows))
        self.assertEqual(len(points), 14)
        point = points["first", "mixed", "port", 1]
        self.assertEqual(point, (3936, 6436, 0, 2048, 4140, 4700))
        self.assertEqual(replay.balance(point), (21064, 584, 876, 1460))
        with self.assertRaisesRegex(ValueError, "unpaired"):
            list(replay.pair(rows[:-1]))
        with self.assertRaisesRegex(ValueError, "duplicate"):
            list(replay.pair(rows + rows[:1]))

    def test_both_later_readings(self):
        rows = [dict(series="first", **r) for m in replay.pages.MODES for r in trials(m)]
        points = dict(replay.pair(rows))
        self.assertEqual(points["first", "fixed", "port", 1][:2], (2576, 2664))
        self.assertEqual(points["first", "fixed", "port", 2][:2], (2576, 2592))

    def test_archive_growth(self):
        missed = set()
        for series in ("first", "review"):
            for mode in replay.pages.MODES:
                root = replay.HERE / series
                order = replay.load(root / mode)
                flags = replay.records(root / f"{mode}.jsonl")
                rows = replay.block(order, flags, mode, series == "review")
                for row in rows:
                    self.assertEqual(row["over"], 0)
                    if replay.failed(row):
                        self.assertEqual(row["build"], "port")
                        missed.add((series, mode, row["work"], row["needed"]))
        self.assertEqual(missed, {
            ("first", "inherit", "mixed", 2107), ("first", "disable", "partial", 6),
            ("first", "disable", "mixed", 146), ("review", "disable", "fixed", 15),
            ("review", "inherit", "fixed", 30), ("review", "inherit", "partial", 1996),
            ("review", "inherit", "mixed", 2175),
        })

    def test_middle_miss_even_after_recovery(self):
        root = replay.HERE / "review"
        order = replay.load(root / "inherit")
        flags = replay.records(root / "inherit.jsonl")
        row = replay.block(order, flags, "inherit", True)[1]
        self.assertEqual(row["quiet_series"], [2544, 2828, 2672])
        self.assertEqual(row["needed"], 30)
        order[0][1]["misses"] = 0
        with self.assertRaisesRegex(ValueError, "missing driver miss"):
            replay.block(order, flags, "inherit", True)

    def test_cost_direction(self):
        comparisons = []
        for series in ("first", "review"):
            for mode in replay.pages.MODES:
                root = replay.HERE / series
                order = replay.load(root / mode)
                flags = replay.records(root / f"{mode}.jsonl")
                rows = replay.block(order, flags, mode, series == "review")
                for work in replay.gate.cold.PLAN:
                    pair = {r["build"]: r for r in rows if r["work"] == work}
                    port, narrow = pair["port"], pair["narrow"]
                    self.assertLess(sum(narrow["first_reads"]), sum(port["first_reads"]))

                    def less_per_reply(key):
                        return narrow[key]*port["served"] < port[key]*narrow["served"]

                    comparisons.append((work == "mixed", less_per_reply("server_ns"),
                                        less_per_reply("active_ns")))
        self.assertEqual(len(comparisons), 16)
        self.assertEqual(sum(cpu for mixed, cpu, _ in comparisons if mixed), 2)
        self.assertEqual(sum(cpu for mixed, cpu, _ in comparisons if not mixed), 7)
        self.assertEqual(sum(rate for mixed, _, rate in comparisons if mixed), 3)

    def test_one_clock_cannot_validate_itself(self):
        # An intentionally implausible positive cost still satisfies
        # the lifetime upper bound. Keep that limitation reproducible.
        order, flags = read("inherit")
        before = replay.block(order, flags, "inherit", False)
        order[1][0]["server_cpu_ns"] = 1
        after = replay.block(order, flags, "inherit", False)
        self.assertLess(after[0]["server_ns"], before[0]["server_ns"])
        self.assertEqual(after[0]["misses"], before[0]["misses"])
