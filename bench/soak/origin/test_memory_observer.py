"""Characterize the current guards. All proc and cgroup inputs are synthetic."""
from copy import deepcopy
from importlib import import_module
from unittest.mock import patch

from . import limits, resources
from .test_limits import SyntheticOrigin, change

samples = import_module("evidence.server_build.b9923a21.rollout.samples")


class MemoryObserver(SyntheticOrigin):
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
