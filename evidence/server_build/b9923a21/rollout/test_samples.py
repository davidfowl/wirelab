"""Synthetic procfs and cgroup evidence for the rollout observer."""
from copy import deepcopy
import json
from pathlib import Path
from unittest.mock import patch

from bench.soak.origin.test_limits import PID, SyntheticOrigin, change
from . import samples


class Observations(SyntheticOrigin):
    def setUp(self):
        super().setUp()
        with (self.process / "status").open("a") as status:
            status.write("Threads:\t17\n")
        (self.process / "limits").write_text("Max open files     512     512     files\n")
        self.fds = self.process / "fd"
        self.fds.mkdir()
        (self.fds / "3").symlink_to("socket:[19]")
        (self.fds / "4").symlink_to("/dev/null")

    def observe(self):
        return samples.sample(self.group, PID, proc=self.proc, mount=self.mount)

    def test_one_origin_from_idle_through_load(self):
        idle = self.observe()
        (self.fds / "5").symlink_to("socket:[20]")
        busy = self.observe()
        saved = json.dumps([idle, busy])
        self.assertNotIn(str(self.mount), saved)
        self.assertNotIn("/dev/null", saved)
        self.assertEqual(busy["identity"]["start_ticks"], 12345)
        self.assertEqual(busy["cpu"]["usage_usec"], 9000000)
        self.assertEqual((busy["fds"], busy["sockets"], busy["threads"]), (3, 2, 17))
        samples.validate(json.loads(saved))

    def test_expected_placement_and_file_limits(self):
        with self.assertRaises(ValueError):
            samples.sample(self.mount, PID, proc=self.proc, mount=self.mount)
        for path, value in ((self.group / "cgroup.procs", f"{PID}\n999"),
                            (self.group / "cpu.max", "300000 100000"),
                            (self.group / "memory.max", "max"),
                            (self.group / "memory.swap.max", "1"),
                            (self.process / "limits", "Max open files 512 1024 files")):
            with self.subTest(path=path), change(path, value), self.assertRaises(ValueError):
                self.observe()

    def test_retry_a_vanished_descriptor_only(self):
        gone = FileNotFoundError(2, "gone", str(self.fds / "5"))
        with patch.object(Path, "readlink", side_effect=[gone, Path("socket:[19]"), Path("/dev/null")]):
            row = self.observe()
        self.assertEqual((row["fd_retries"], row["sockets"], row["fds"]), (1, 1, 2))

    def test_limits_and_replay(self):
        first, last = self.observe(), self.observe()
        last.update(hwm_kib=176 << 10, peak_bytes=384 << 20, fds=448, sockets=65)
        samples.validate([first, last])
        for field, value in (("identity.start_ticks", 12346), ("identity.group_inode", 0),
                             ("cpu.usage_usec", 1), ("events.oom", 1), ("began_ns", 0),
                             ("peak_bytes", (384 << 20) + 1), ("hwm_kib", (176 << 10) + 1),
                             ("soft", 511), ("hard", 513), ("fds", 449), ("sockets", 66),
                             ("fds", 64), ("threads", 0), ("fd_retries", False)):
            row = deepcopy(last)
            container, _, key = field.rpartition(".")
            (row[container] if container else row)[key] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                samples.validate([first, row])
        for invalid in ([], [None], [{}], [last, first]):
            with self.assertRaises(ValueError):
                samples.validate(invalid)
