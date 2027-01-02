"""Exercise readiness receipts using synthetic process and cgroup trees."""
import json
from shutil import copytree
from unittest.mock import patch

from bench.soak.origin.test_limits import PID, SyntheticOrigin, change
from . import receipt


class Receipt(SyntheticOrigin):
    def setUp(self):
        super().setUp()
        self.rows = []
        for offset, port in enumerate(receipt.PORTS):
            pid = PID + offset
            process = self.process if not offset else copytree(self.process, self.proc / str(pid))
            name = f"wirelab-origin@{port}.service"
            unit = copytree(self.group, self.mount / name)
            (unit / "cgroup.procs").write_text("")
            leaf = copytree(self.group, unit / "origin")
            (leaf / "cgroup.procs").write_text(str(pid))
            (process / "cgroup").write_text(f"0::/{name}/origin\n")
            (unit / "wrapper").mkdir()
            (unit / "wrapper/cgroup.procs").write_text(str(pid + 10))
            self.rows.append(self.read(port))

    def read(self, port):
        with patch.object(receipt.subprocess, "check_output", return_value=f"/wirelab-origin@{port}.service\n"):
            return receipt.snapshot(port, proc=self.proc, mount=self.mount)

    def test_replay(self):
        receipt.check(json.loads(json.dumps(self.rows)))
        first, last = self.rows
        for rows in ([last, first], [first], [first, dict(last, wrapper_pid=PID)],
                     [first, dict(last, wrapper_inode=first["parent"]["group_inode"])]):
            with self.assertRaises(ValueError):
                receipt.check(rows)

    def test_recompute_limits(self):
        for group, key, value in (("parent", "swap", "max"), ("parent", "peak_bytes", 1),
                                  ("parent", "events", {"high": 1}), ("origin", "processes", 2),
                                  ("origin", "issues", ["failed"])):
            with patch.dict(self.rows[0][group], {key: value}), self.assertRaises(ValueError):
                receipt.check(self.rows)

    def test_unit_and_wrapper(self):
        unit = self.mount / "wirelab-origin@8100.service"
        for file, value in (("wrapper/cgroup.procs", "1 2"), ("origin/cgroup.procs", ""),
                            ("cpu.max", "500000 100000"), ("memory.max", "max"), ("memory.swap.max", "1")):
            with change(unit / file, value), self.assertRaises(ValueError):
                self.read(8100)


class Lifetime(SyntheticOrigin):
    def setUp(self):
        super().setUp()

        def sample(i):
            row = self.sample()
            row["identity"]["pid"] += i
            return row

        def unit(i):
            return dict(origin=sample(i), parent=dict(peak_bytes=48 << 20))

        self.report = dict(units=[unit(i) for i in range(3)], samples=[
            dict(first=i, readings=[dict(sample(j), service=unit(j)) for j in (i, i + 1)])
            for i in (0, 1)])
        self.first = self.report["samples"][0]["readings"][1]
        self.last = self.report["samples"][1]["readings"][0]

    def test_check_both_reads_and_readiness(self):
        original = json.dumps(self.report)
        receipt.check_lifetimes(self.report)
        # Only the secondary observation moves. The two primary reads agree.
        second = self.first["service"]["origin"]
        for value in (32767, 32769, (176 << 10) + 1):
            with patch.dict(second, hwm_kib=value), self.assertRaises(ValueError):
                receipt.check_lifetimes(self.report)
        with patch.dict(self.report["units"][1]["origin"], hwm_kib=32769), self.assertRaises(ValueError):
            receipt.check_lifetimes(self.report)
        self.assertEqual(original, json.dumps(self.report))

    def test_unit_and_origin_ceilings(self):
        parent = self.last["service"]["parent"]
        origin = self.last["service"]["origin"]
        with patch.dict(parent, peak_bytes=384 << 20), patch.dict(origin, peak_bytes=384 << 20, hwm_kib=176 << 10):
            receipt.check_lifetimes(self.report)
        for row, change in ((parent, dict(peak_bytes=(384 << 20) + 1)),
                            (parent, dict(peak_bytes=(48 << 20) - 1)),
                            (origin, dict(peak_bytes=(384 << 20) + 1)),
                            (origin, dict(hwm_kib=(176 << 10) + 1)),
                            (origin["identity"], dict(start_ticks=999)),
                            (origin["identity"], dict(group_inode=123)),
                            (origin["cpu"], dict(usage_usec=8999999))):
            with self.subTest(change=change), patch.dict(row, change), self.assertRaises(ValueError):
                receipt.check_lifetimes(self.report)
