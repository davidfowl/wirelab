"""The additional snapshot must neither change the guard nor mix generations."""
from copy import deepcopy
from importlib import import_module
from types import SimpleNamespace
from unittest.mock import patch

from ..test_limits import PID, SyntheticOrigin, change
from . import rollup

run = import_module("evidence.server_build.b9923a21.rollout.run")


class RollupTests(SyntheticOrigin):
    def setUp(self):
        super().setUp()
        with (self.process / "status").open("a") as status:
            status.write("Threads:\t3\n")
        (self.process / "limits").write_text("Max open files     512     512     files\n")
        (self.process / "fd").mkdir()
        (self.process / "fd/5").symlink_to("socket:[12]")
        self.snapshot = self.process / "smaps_rollup"
        self.snapshot.write_text("Rss: 17408 kB\nPss: 10000 kB\n")

    def observe(self, enabled=True):
        return run.samples.sample(self.group, PID, rss_rollup=enabled, proc=self.proc, mount=self.mount)

    def test_capture_and_original_guard(self):
        first, last = self.observe(), self.observe()
        self.assertEqual(first["rollup"]["rss_kib"], 17408)
        self.assertEqual(first["rss_kib"], 16384)
        self.assertLessEqual(first["began_ns"], first["rollup"]["began_ns"])
        self.assertLessEqual(first["rollup"]["ended_ns"], first["ended_ns"])
        last["hwm_kib"] -= 1
        with self.assertRaisesRegex(ValueError, "lifetime counter decreased"):
            run.samples.validate([first, last])
        with change(self.snapshot, None):
            self.assertNotIn("rollup", self.observe(False))
            with self.assertRaises(FileNotFoundError):
                self.observe()

    def test_bad_snapshot(self):
        for raw in ("Pss: 1 kB", "Rss: 1 kB\nRss: 1 kB", "Rss: -1 kB", "Rss: 99 MB"):
            with self.subTest(raw=raw), change(self.snapshot, raw), self.assertRaises(ValueError):
                self.observe()

    def test_replaced_during_rollup(self):
        stat = self.process / "stat"

        def replace(process):
            stat.write_text(stat.read_text().replace("12345", "12346"))
            return original(process)

        original = rollup.read
        with patch.object(rollup, "read", side_effect=replace), \
                self.assertRaisesRegex(ValueError, "changed during sampling"):
            self.observe()

    def test_summary_separates_both_fallbacks(self):
        args = SimpleNamespace(groups=[self.group] * 3, output=self.proc, rss_rollup=True)
        report = dict(samples=[])
        monitor = run.Monitor(args, report)
        process = SimpleNamespace(pid=PID)
        with patch.object(run.samples, "sample", side_effect=[self.observe() for _ in range(4)]) as sample:
            for i in range(2):
                monitor.record(lambda: 1, "ready", i, process, process)
            sample.assert_called_with(self.group, PID, rss_rollup=True)
        report["samples"][1]["readings"][1]["rollup"]["rss_kib"] += 1
        saved = deepcopy(report)
        summary = rollup.summarize(report)
        self.assertEqual([entry["count"] for entry in summary], [1, 2, 1])
        self.assertEqual([entry["largest_absolute_difference_kib"] for entry in summary], [1024, 1024, 1025])
        self.assertEqual(report, saved)
        data = report["samples"][0]["readings"][0]["rollup"]
        for edit in (dict(began_ns=0), dict(ended_ns=data["began_ns"] - 1), dict(rss_kib=True)):
            with patch.dict(data, edit), self.assertRaises(ValueError):
                rollup.summarize(report)
