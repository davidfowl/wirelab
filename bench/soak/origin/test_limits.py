"""Read synthetic Linux process and cgroup v2 files without changing host limits."""
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from .limits import inspect, issues

PID = 4242


@contextmanager
def change(path, value):
    original = path.read_text()
    if value is None:
        path.unlink()
    else:
        path.write_text(value + "\n")
    try:
        yield
    finally:
        path.write_text(original)


class SyntheticOrigin(TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.proc = root / "proc"
        self.process = self.proc / str(PID)
        self.process.mkdir(parents=True)
        (self.process / "cgroup").write_text("0::/origin\n")
        (self.process / "status").write_text(
            "Name:\tserver\nVmHWM:\t32768 kB\nVmRSS:\t16384 kB\nCpus_allowed_list:\t0-3\n")
        # Field 22 is starttime, following the process name and state.
        (self.process / "stat").write_text(f"{PID} (test) server) S " + "0 " * 18 + "12345 " + "0 " * 30 + "\n")
        self.mount = root / "cgroup"
        self.group = self.mount / "origin"
        self.group.mkdir(parents=True)
        self.files = {
            "cpu.max": "400000 100000", "cpuset.cpus.effective": "0-3",
            "memory.max": "536870912", "memory.high": "max", "memory.swap.max": "0",
            "cgroup.procs": str(PID), "cgroup.stat": "nr_descendants 0",
            "cpu.stat": "usage_usec 9000000\nnr_throttled 3\nthrottled_usec 1234",
            "memory.events": "high 0\nmax 0\noom 0\noom_kill 0",
            "memory.current": "20971520", "memory.peak": "41943040",
        }
        for name, value in self.files.items():
            (self.group / name).write_text(value + "\n")

    def sample(self):
        return inspect(PID, proc=self.proc, mount=self.mount)


class OriginLimits(SyntheticOrigin):
    def test_dedicated_origin(self):
        row = self.sample()
        self.assertEqual(row["issues"], [])
        self.assertEqual(row["cpu"], dict(usage_usec=9000000, nr_throttled=3, throttled_usec=1234))
        self.assertEqual((row["current_bytes"], row["peak_bytes"]), (20971520, 41943040))
        self.assertEqual((row["rss_kib"], row["hwm_kib"]), (16384, 32768))

    def test_identity_across_observations(self):
        first = self.sample()["identity"]
        self.assertEqual(first, dict(pid=PID, start_ticks=12345, group_inode=self.group.stat().st_ino,
                                     effective=[0, 1, 2, 3], allowed=[0, 1, 2, 3]))
        stat = self.process / "stat"
        with change(stat, stat.read_text().replace("12345", "12346")):
            self.assertNotEqual(self.sample()["identity"], first)
        status = self.process / "status"
        with change(status, status.read_text().strip().replace("0-3", "4-7")), \
                change(self.group / "cpuset.cpus.effective", "4-7"):
            moved = self.sample()
            self.assertEqual(moved["issues"], [])
            self.assertNotEqual(moved["identity"], first)

    def test_replay_does_not_trust_stored_issues(self):
        row = self.sample()
        self.assertFalse(issues(dict(row, issues=["stale"])))
        self.assertTrue(issues(dict(row, member=False)))
        self.assertTrue(issues(dict(row, ancestors=[dict(row["limits"], quota_us=100000)])))
        self.assertTrue(issues(dict(row, events=dict(row["events"], high=1))))
        self.assertTrue(issues(dict(row, identity=dict(row["identity"], allowed=[0, 1, 2, 4]))))

    def test_inconsistent_replay(self):
        row = self.sample()
        for change in (dict(allowed_cpus=3), dict(identity=dict(row["identity"], effective=[0, 0, 2, 3])),
                       dict(identity=dict(row["identity"], pid=True)), dict(limits=dict(row["limits"], period_us=0))):
            with self.subTest(change=change), self.assertRaises(ValueError):
                issues(dict(row, **change))

    def test_each_memory_event_is_retained_and_reported(self):
        for event in ("high", "max", "oom", "oom_kill"):
            with self.subTest(event=event):
                events = self.files["memory.events"].replace(f"{event} 0", f"{event} 2")
                (self.group / "memory.events").write_text(events + "\n")
                row = self.sample()
                self.assertEqual(row["events"][event], 2)
                self.assertTrue(row["issues"])

    def test_quota_depends_on_period(self):
        for quota, matches in (("200000 50000", True), ("400000 200000", False),
                               ("500000 100000", False), ("max 100000", False)):
            with self.subTest(quota=quota):
                (self.group / "cpu.max").write_text(quota + "\n")
                self.assertEqual(not self.sample()["issues"], matches)

    def test_other_limits_and_shared_groups(self):
        for name, value in (("memory.max", "max"), ("memory.max", "17179869184"),
                            ("memory.max", "268435456"), ("memory.high", "268435456"),
                            ("memory.swap.max", "max"), ("cpuset.cpus.effective", "0-1"),
                            ("cgroup.procs", f"{PID}\n123"), ("cgroup.procs", "123"),
                            ("cgroup.stat", "nr_descendants 1")):
            with self.subTest(name=name, value=value), change(self.group / name, value):
                self.assertTrue(self.sample()["issues"])

    def test_visible_parent_limits(self):
        for name in ("cpu.max", "memory.max", "memory.high"):
            (self.mount / name).write_text(self.files[name] + "\n")
        self.assertEqual(self.sample()["issues"], [])
        for name, value in (("cpu.max", "150000 50000"), ("memory.max", "268435456"),
                            ("memory.high", "268435456")):
            with self.subTest(name=name), change(self.mount / name, value):
                self.assertTrue(self.sample()["issues"])

    def test_process_affinity(self):
        status = self.process / "status"
        for allowed in ("0-2", "1-4"):
            with self.subTest(allowed=allowed), change(status, status.read_text().strip().replace("0-3", allowed)):
                self.assertTrue(self.sample()["issues"])

    def test_nonconsecutive_cpus(self):
        status = self.process / "status"
        status.write_text(status.read_text().replace("0-3", "0-1,4,7"))
        (self.group / "cpuset.cpus.effective").write_text("0,1,4,7\n")
        self.assertEqual(self.sample()["issues"], [])

    def test_missing_observations(self):
        for path in [*self.group.iterdir(), *self.process.iterdir()]:
            with self.subTest(name=path.name), change(path, None), self.assertRaises((OSError, ValueError)):
                self.sample()

    def test_malformed_input(self):
        for path, value in ((self.process / "stat", "unreadable"), (self.process / "cgroup", "1:cpu:/origin"),
                            (self.process / "status", "Cpus_allowed_list:\t0-3"),
                            (self.group / "cpuset.cpus.effective", "0-"),
                            (self.group / "memory.swap.max", "unknown"),
                            (self.group / "memory.current", "unknown"), (self.group / "cpu.max", "400000 0"),
                            (self.group / "memory.events", "high 0\nmax 0\noom 0")):
            with self.subTest(name=path.name), change(path, value), self.assertRaises((OSError, ValueError)):
                self.sample()
