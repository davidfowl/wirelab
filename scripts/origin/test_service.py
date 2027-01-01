"""Use real child processes for service shutdown, exit and timeout behavior."""
from configparser import ConfigParser
from contextlib import contextmanager
import os
from pathlib import Path
import select
import signal
import subprocess
import sys
import unittest
from unittest.mock import patch

from bench.soak.origin.test_limits import PID, SyntheticOrigin, change

from . import service


@contextmanager
def launch(code):
    # Give even the deliberately hung child a test-owned cleanup boundary.
    with subprocess.Popen([sys.executable, "-IB", service.__file__, sys.executable, "-IB", "-c", code],
                          stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          start_new_session=True) as wrapper:
        try:
            yield wrapper
        finally:
            if wrapper.poll() is None:
                os.killpg(wrapper.pid, signal.SIGKILL)


def ready(wrapper):
    if not select.select([wrapper.stdout], [], [], 5)[0]:
        raise TimeoutError("test child never started")
    return int(wrapper.stdout.readline())


CHILD = """
import os, sys, time
print(os.getpid(), flush=True)
assert sys.stdin.buffer.read() == b""
"""


class ServiceTests(unittest.TestCase):
    def test_unrequested_exit_fails_even_on_zero(self):
        for status in (0, 7):
            with self.subTest(status=status), launch(f"raise SystemExit({status})") as wrapper:
                _, log = wrapper.communicate(timeout=5)
                self.assertEqual(wrapper.returncode, 1)
                self.assertEqual(log, f"service: premature child exit {status}\n".encode())

    def test_child_status_after_eof(self):
        for status in (0, 7):
            with self.subTest(status=status), launch(CHILD + f"raise SystemExit({status})") as wrapper:
                ready(wrapper)
                wrapper.terminate()
                _, log = wrapper.communicate(timeout=5)
                self.assertEqual(wrapper.returncode, int(status != 0))
                self.assertEqual(log, f"service: stdin closed\nservice: child exited {status}\n".encode())

    def test_unresponsive_child_is_reaped(self):
        with launch(CHILD + "time.sleep(60)") as wrapper:
            pid = ready(wrapper)
            wrapper.terminate()
            _, log = wrapper.communicate(timeout=service.STOP_SECONDS + 2)
            self.assertEqual(wrapper.returncode, 1)
            self.assertEqual(log, b"service: stdin closed\nservice: drain timed out\n")
            with self.assertRaises(ProcessLookupError):
                os.kill(pid, 0)

    def test_unit_caps_both_subgroups(self):
        unit = ConfigParser(interpolation=None)
        unit.read(Path(__file__).with_name("wirelab-origin@.service"))
        options = unit["Service"]
        self.assertIn("--unit", options["ExecStart"].split())
        self.assertEqual(options["DelegateSubgroup"], "wrapper")
        self.assertEqual(set(options["Delegate"].split()), {"cpu", "cpuset", "memory"})
        self.assertEqual((options["AllowedCPUs"], options["CPUQuota"]), ("0-3", "400%"))
        self.assertEqual(options["KillMode"], "mixed")
        self.assertEqual(options["TimeoutStopSec"], f"{service.STOP_SECONDS + 2}s")
        self.assertEqual((options["MemoryMax"], options["MemorySwapMax"]), ("512M", "0"))
        self.assertEqual(options["LimitNOFILE"], "512")
        self.assertEqual(options["WorkingDirectory"], "/opt/wirelab/origins/%i")
        self.assertEqual(options["ExecStart"].split()[-5:], ["./Probe.dll", "%i", "64", "33554432", "--outcomes"])
        self.assertIn("DOTNET_GCHeapHardLimit=0x6000000", options["Environment"].split())


class DelegatedOrigin(SyntheticOrigin):
    def test_origin_alone_in_leaf(self):
        unit = self.mount / "wirelab-origin@8100.service"
        wrapper = unit / "wrapper"
        wrapper.mkdir(parents=True)
        (wrapper / "cgroup.procs").write_text("42")
        membership = self.process / "cgroup"
        membership.write_text(f"0::/{unit.name}/wrapper\n")
        with patch.object(os, "getpid", return_value=PID):
            service.enter_origin(membership, self.mount)
        # Supply kernel-generated fields independently of the launch settings.
        leaf = unit / "origin"
        membership.write_text(f"0::/{unit.name}/origin\n")
        for name, value in self.files.items():
            if not (leaf / name).exists():
                (leaf / name).write_text(value)
        for name in ("cpu.max", "memory.max", "memory.high"):
            (unit / name).write_text(self.files[name])
        self.assertEqual((unit / "cgroup.subtree_control").read_text(), "+cpu +cpuset +memory")
        self.assertEqual(self.sample()["issues"], [])
        with change(leaf / "cgroup.procs", f"{PID}\n42"):
            self.assertIn("origin must be alone in a leaf group", self.sample()["issues"])

    def test_missing_delegation_or_existing_leaf_stops_launch(self):
        membership = self.process / "cgroup"
        for path in ("", "other.service/wrapper", "wirelab-origin@8100.service", "../wrapper"):
            membership.write_text(f"0::/{path}\n")
            with self.assertRaises(ValueError):
                service.enter_origin(membership, self.mount)
        unit = self.mount / "wirelab-origin@8100.service"
        (unit / "origin").mkdir(parents=True)
        membership.write_text(f"0::/{unit.name}/wrapper\n")
        with self.assertRaises(FileExistsError):
            service.enter_origin(membership, self.mount)
