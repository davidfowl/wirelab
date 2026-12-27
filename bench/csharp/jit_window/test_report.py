import unittest
from unittest.mock import MagicMock, patch

from .capture import driver, measured
from .report import HERE, controls, phases, previous, quiet, reference, unaccounted, validate


class Boundaries(unittest.TestCase):
    def test_inner_scope(self):
        # Exercise the real pinned driver around a scripted pipe, no listeners.
        events = []
        proc = MagicMock()
        proc.__enter__.return_value = proc
        proc.pid = 2
        proc.stdin.write.side_effect = lambda text: events.append(text.strip())
        proc.stdout.read.return_value = ""
        proc.wait.return_value = proc.poll.return_value = 0
        lines = iter(("ready", "4096,1000000,1,2,40"))

        def line(_):
            text = next(lines)
            events.append(text.split(",")[0])
            return text

        def clock(pid):
            def tick():
                events.append(pid)
                return len(events)
            return tick

        def read():
            events.append("sample")
            return len(events)

        prior = driver.nullcontext
        with patch.object(driver.subprocess, "Popen", return_value=proc), \
                patch.object(driver.select, "select", return_value=([1], [], [])), \
                patch.multiple(driver, line=line, process_clock=clock, memory=lambda *args: 1,
                               snapshot=lambda pid: {}, attribute=lambda *args: {}):
            result = measured(read, "client", 1, 1024)
        self.assertEqual((result["go"], result["done"]), (2, 9))
        self.assertEqual(events, ["ready", "sample", 1, 2, "go", "4096", 1, 2, "sample", "closed"])
        self.assertIs(driver.nullcontext, prior)

    def test_missing_scope(self):
        with patch.object(driver, "run", return_value={}):
            with self.assertRaises(ValueError):
                measured(None, None, 1, 1024)

    def test_outer_delta_does_not_imply_inner_delta(self):
        row = {name: dict.fromkeys(previous.ALL, n)
               for name, n in zip(("first", "go", "done", "last"), (7, 11, 11, 12))}
        self.assertTrue(quiet(row))
        self.assertFalse(previous.quiet(row))
        self.assertEqual(phases(row, "methods"), [4, 0, 1])
        row["done"]["ticks"] += 1
        self.assertFalse(quiet(row))

    def test_controls(self):
        tiers = previous.load(HERE / "tiers.jsonl")
        controls(tiers, reference())
        tiers[1]["focus"] = tiers[0]["focus"]
        with self.assertRaisesRegex(ValueError, "tier"):
            controls(tiers, reference())


class Replay(unittest.TestCase):
    def setUp(self):
        self.rows = previous.load(HERE / "trials.jsonl")
        self.first = self.rows[0]["windows"][0]

    def reject(self, message):
        with self.assertRaisesRegex(ValueError, message):
            validate(self.rows, reference())

    def test_valid(self):
        self.assertEqual(len(validate(self.rows, reference())), 2)

    def test_wrong_setting(self):
        self.rows[2]["pgo"] = None
        self.reject("identity")

    def test_changed_library(self):
        self.rows[1]["ids"]["Http11.dll"] = "c" * 64
        self.reject("identity")

    def test_earlier_driver(self):
        self.rows[0]["ids"]["driver"] = "b" * 64
        self.reject("identity")

    def test_overlapping_read(self):
        self.first["go"]["before"] = self.first["first"]["after"]
        self.reject("order")

    def test_inner_counter_regression(self):
        self.first["done"]["methods"] = self.first["go"]["methods"] - 1
        self.reject("regression")

    def test_clock_short_by_one(self):
        self.first["done"]["before"] = self.first["go"]["after"] + self.first["wall_ns"] - 1
        self.reject("coverage")

    def test_probe_stopped(self):
        row = self.rows[0]
        row["control"]["local"] = row["windows"][-1]["last"]["local"]
        self.reject("positive control")

    def test_unmatched_wait(self):
        self.first["server"]["wait_ns"].clear()
        self.reject("scheduling")

    def test_idle_and_warmup_cpu_not_free(self):
        second, third = self.rows[0]["windows"][1:3]
        third["lifetime_ns"] = second["lifetime_ns"] + third["server"]["cpu_ns"]
        self.reject("outside measured")

    def test_flat_counters_can_hide_named_thread_progress(self):
        w = self.rows[0]["windows"][-1]
        self.assertTrue(quiet(w))
        self.assertEqual(w["server"]["groups_ns"]["jit"], 255155084)
        self.assertEqual(unaccounted(w), 238941590)
        w["server"]["groups_ns"]["other"] += 238941591
        self.assertEqual(unaccounted(w), 0)

    def test_offset_without_delta_survives(self):
        for w in self.rows[0]["windows"]:
            for s in ("first", "go", "done", "last"):
                w[s]["il"] += 1
        self.rows[0]["control"]["il"] += 1
        validate(self.rows, reference())
