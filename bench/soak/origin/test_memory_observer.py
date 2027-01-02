"""Characterize the current guards. All proc and cgroup inputs are synthetic."""
from copy import deepcopy
from importlib import import_module
from unittest.mock import patch

from . import limits, resources
from .observer import rollup
from .test_limits import PID, SyntheticOrigin, change

samples = import_module("evidence.server_build.b9923a21.rollout.samples")


class MemoryObserver(SyntheticOrigin):
    def inspect_rollup(self):
        return limits.inspect(PID, self.proc, self.mount, rss_rollup=True)

    def test_optional_rollup_preserves_status_and_timing(self):
        original = self.sample()
        self.assertNotIn("rollup", original)
        (self.process / "smaps_rollup").write_text("Rss: 40000 kB\n")
        with patch.object(rollup, "monotonic_ns", side_effect=[10, 15]):
            row = self.inspect_rollup()
        self.assertEqual(row.pop("rollup"), dict(rss_kib=40000, began_ns=10, ended_ns=15))
        self.assertEqual(row, original)
        self.assertEqual((row["rss_kib"], row["hwm_kib"]), (16384, 32768))

    def test_requested_rollup_must_be_readable_and_valid(self):
        with self.assertRaises(FileNotFoundError):
            self.inspect_rollup()
        (self.process / "smaps_rollup").write_text("Rss: 99 MB\n")
        with self.assertRaisesRegex(ValueError, "invalid rollup RSS"):
            self.inspect_rollup()

    def test_rollup_inside_identity_check(self):
        (self.mount / "other").mkdir()
        stat = self.process / "stat"
        for path, value in ((stat, stat.read_text().replace("12345", "12346")),
                            (self.process / "cgroup", "0::/other")):
            def moved(process):
                self.assertEqual(process, self.process)
                path.write_text(value)
                return dict(rss_kib=100, began_ns=10, ended_ns=15)

            with self.subTest(field=path.name), change(path, path.read_text().strip()), \
                    patch.object(rollup, "read", side_effect=moved), \
                    self.assertRaisesRegex(ValueError, "changed during sampling"):
                self.inspect_rollup()

    def read(self, tick):
        return dict(self.sample(), began_ns=tick, ended_ns=tick + 1,
                    soft=512, hard=512, threads=4, fds=8, sockets=1, fd_retries=0)

    def test_process_estimate_can_fall_while_group_peak_rises(self):
        status = self.process / "status"
        with change(status, status.read_text().strip().replace("32768", "74996").replace("16384", "74996")), \
                change(self.group / "memory.peak", "45056000"):
            first = self.read(1)
        with change(status, status.read_text().strip().replace("32768", "74416").replace("16384", "73124")), \
                change(self.group / "memory.peak", "45068288"):
            last = self.read(3)
        self.assertEqual(first["identity"], last["identity"])
        self.assertGreater(last["peak_bytes"], first["peak_bytes"])
        self.assertEqual(first["hwm_kib"] - last["hwm_kib"], 580)
        before = deepcopy([first, last])
        with self.assertRaisesRegex(ValueError, "lifetime counter decreased"):
            resources.validate(last, first)
        with self.assertRaisesRegex(ValueError, "lifetime counter decreased"):
            samples.validate([first, last])
        self.assertEqual([first, last], before)

    def test_gauges_can_fall_but_cumulative_counters_cannot(self):
        first, last = self.read(1), self.read(3)
        last.update(rss_kib=10000, current_bytes=10000000)
        samples.validate([first, last])
        for change_one in (dict(peak_bytes=last["peak_bytes"] - 1),
                           dict(cpu=last["cpu"] | {"usage_usec": 1})):
            with self.subTest(change=change_one), self.assertRaisesRegex(ValueError, "lifetime counter"):
                samples.validate([first, last | change_one])

    def test_intermediate_ceiling_breach_before_recovery(self):
        first, middle, end = [self.read(i) for i in (1, 3, 5)]
        # The very first breach must fail even if a subsequent value is lower.
        middle.update(hwm_kib=176 << 10, peak_bytes=384 << 20)
        samples.validate([first, middle])
        for key in ("hwm_kib", "peak_bytes"):
            breach = middle | {key: middle[key] + 1}
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "ceiling exceeded"):
                samples.validate([first, breach, end])

    def test_replacement_between_samples(self):
        first, last = self.read(1), self.read(3)
        for key in ("start_ticks", "pid", "group_inode"):
            identity = last["identity"].copy()
            identity[key] += 1
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "origin or limits changed"):
                samples.validate([first, last | dict(identity=identity)])

    def test_replacement_during_inspection(self):
        start, group, inode = limits.identity(self.process, self.mount)
        for after in ((start + 1, group, inode), (start, group, inode + 1),
                      (start, self.mount / "other", inode)):
            with self.subTest(after=after), \
                    patch.object(limits, "identity", side_effect=[(start, group, inode), after]), \
                    self.assertRaisesRegex(ValueError, "changed during sampling"):
                self.sample()
