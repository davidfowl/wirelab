"""Replay recorded handoffs, including the unconfirmed effective listen limit."""
from contextlib import redirect_stderr
from copy import deepcopy
from io import StringIO
import json
from pathlib import Path
import subprocess
import sys
from unittest import TestCase
from unittest.mock import patch

from . import backlog, pressure, test_samples

HERE = Path(__file__).parent


class Backlog(TestCase):
    def setUp(self):
        self.rows = json.loads((HERE / "backlog.json").read_bytes())
        self.row = self.rows[-1]
        self.step = self.row["step"]
        self.data = self.step["backlog"]
        self.first, self.before, self.after, self.last = self.data["readings"]

    def test_retained_miss(self):
        run = subprocess.run([sys.executable, "-B", "-m", backlog.__name__, "--replay", HERE / "backlog.json"],
                             capture_output=True, text=True, timeout=10)
        self.assertEqual(run.returncode, 3, run.stderr)
        self.assertEqual(run.stderr.count("unconfirmed"), 2)
        self.assertEqual(run.stdout, (HERE / "backlog.trace").read_text())
        self.assertEqual([r["observer"] for r in self.rows], ["a9d21aab61accfab465408911e7fe7886bdb5daf"] * 2)
        with self.assertRaisesRegex(ValueError, "backlog replay"):
            pressure.validate(self.rows)

    def test_hosted_capture_and_trace(self):
        path = HERE / "hosted-backlog"
        rows = json.loads((path / "backlog.json").read_bytes())
        machine = (path / "machine.txt").read_text().splitlines()
        self.assertEqual(machine[1], "7df10e0b67127f11eebfe78ca11e98c751d053bb 53122453152 1")
        for row in rows:
            self.assertEqual(row["observer"], machine[1].split()[0])
            self.assertTrue(backlog.check_queue(row))
        self.assertEqual(machine[-3:], [rows[0]["nginx"], *(b["archive"] for b in rows[0]["builds"])])
        with redirect_stderr(StringIO()):
            self.assertEqual(backlog.validate(rows, hosted=True), (HERE / "backlog.trace").read_text())

    def test_measured_limit_required_separately(self):
        self.assertFalse(backlog.check_queue(self.row))
        for sample in self.data["readings"]:
            sample["backlog"] = backlog.DEPTH
        self.assertTrue(backlog.check_queue(self.row))

    def test_changed_listener_or_depth(self):
        for item, change in (
            (self.after["listener"], dict(inode=1)),
            (self.after, dict(ss_queued=1023)),
            (self.before, dict(queued=1023, ss_queued=1023)),
            (self.first, dict(active=63)),
            (self.last, dict(queued=1)),
            (self.before, dict(backlog=backlog.DEPTH)),
            (self.last, dict(ListenDrops=self.first["ListenDrops"] + 1)),
            (self.after, dict(hard=2048)),
            (self.before, dict(fds=449)),
            (self.after, dict(began_ns=self.data["base_ns"] + self.step["lost"])),
            (self.data, dict(vacancy=self.step["takeover"])),
            (self.data, dict(queued=self.step["lost"])),
        ):
            with self.subTest(change=change), patch.dict(item, change), self.assertRaises(ValueError):
                backlog.check_queue(self.row)

    def test_hosted_replay_requires_resource_evidence(self):
        with self.assertRaisesRegex(ValueError, "missing hosted"):
            backlog.validate(self.rows, hosted=True)

    def test_hosted_sample_brackets_and_placement(self):
        fixture = test_samples.Observations()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        template = fixture.observe()
        for index, row in enumerate(self.rows):
            data = row["step"]["backlog"]
            starts = (data["base_ns"], data["readings"][1]["ended_ns"], data["readings"][3]["ended_ns"])
            row["pids"] = [2 * index + 1, 2 * index + 2]
            row["limits"] = [[], []]
            for side, readings in enumerate(row["limits"]):
                number = 2 * index + side + 1
                for start in starts:
                    sample = deepcopy(template)
                    sample["identity"].update(pid=number, group_inode=number + 10)
                    sample.update(began_ns=start + 2 * side, ended_ns=start + 2 * side + 1)
                    sample.update(sockets=2, fds=10)
                    readings.append(sample)
            row["limits"][1][1].update(sockets=66, fds=115)
        backlog.check_limits(self.rows)
        old, new = self.row["limits"]
        with patch.dict(self.row, limits=[new, old]), self.assertRaisesRegex(ValueError, "wrong origin process"):
            backlog.check_limits(self.rows)
        for target, change in (
            (new[1], dict(sockets=65)),
            (new[1], dict(peak_bytes=385 << 20)),
            (old[1], dict(began_ns=old[1]["began_ns"] - 1)),
            (new[2], dict(ended_ns=self.data["base_ns"] + self.data["empty"] + 1)),
            (new[1]["identity"], dict(pid=5)),
            (old[2]["identity"], dict(group_inode=44)),
            (new[0], dict(began_ns=old[0]["began_ns"])),
        ):
            with self.subTest(change=change), patch.dict(target, change), self.assertRaises(ValueError):
                backlog.check_limits(self.rows)
        for sample in new:
            sample["identity"]["group_inode"] = self.rows[0]["limits"][0][0]["identity"]["group_inode"]
        with self.assertRaisesRegex(ValueError, "different process and cgroup"):
            backlog.check_limits(self.rows)

    def test_original_connections_and_outcomes(self):
        replies = self.data["replies"]
        for key, change in (
            ("replies", replies[:-1] + replies[:1]),
            ("replies", [False] + replies[1:]),
            ("replies", replies[::-1]),
            ("grants", self.data["grants"][:-1]),
            ("finals", self.data["finals"][:-1]),
        ):
            with self.subTest(key=key), patch.dict(self.data, {key: change}), self.assertRaises(ValueError):
                backlog.check_queue(self.row)
        self.row["outcomes"][1]["Completed"] -= 1
        with redirect_stderr(StringIO()), self.assertRaisesRegex(ValueError, "completion"):
            backlog.validate(self.rows)
