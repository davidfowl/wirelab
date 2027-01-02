"""Offline controls only. An earlier pair's real reports must never count for RC12."""
import gzip
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase

from evidence.server_build.b9923a21.rollout import replay as shared
from evidence.server_build.d994cb7c.rollout import replay as previous
from . import replay, run


class Rehearsal(TestCase):
    def test_pair(self):
        old, new = run.Monitor(SimpleNamespace(groups=[], rss_rollup=False, output=None), {}).targets
        run.edge.distinct(old.record, old.digest, new)
        self.assertEqual([old.record["revision"], new.record["revision"]], [run.RC11, run.RC12])
        self.assertEqual(old.digest, "90610671d7a6725ff8dad18bafe33673db1eddc4dec5d4528f1e51a9478e111d")
        self.assertEqual(new.digest, "c9e1e99f5d1e491fb73fd7af729dd64a90eabc03e5d1f37392ce401e260fc245")

    def test_earlier_results_only_match_the_earlier_pair(self):
        folder = previous.HERE
        args = (json.loads((folder / "report.json").read_bytes()),
                gzip.decompress((folder / "traffic.json.gz").read_bytes()),
                (folder / "switches.trace").read_text(), 0)
        shared.check_pair(*args, previous.run.targets())
        with self.assertRaisesRegex(ValueError, "wrong applications"):
            shared.check_pair(*args, run.targets())
        with self.assertRaisesRegex(ValueError, "wrong applications"):
            shared.check_pair(*args, previous.run.targets()[::-1])

    def test_machine_inputs(self):
        old, new = run.targets()
        sha = "a" * 40
        nginx = "b" * 64
        report = dict(nginx=nginx, service_cpus=[0, 1, 2, 3], driver_cpu=None)
        machine = ["azure-rollout", sha, "host", run.RC11, run.RC12, f"{nginx}  /tmp/nginx/objs/nginx",
                   f"{old.digest}  /srv/wirelab/RC11_ZIP.zip", f"{new.digest}  /srv/wirelab/RC12_ZIP.zip",
                   "workload=rc12", "0-3"]
        replay.check_machine(machine, sha, report, (old, new))
        for i in (0, 1, 3, 4, 5, 6, 7, 8, 9):
            with self.subTest(line=i), self.assertRaises(ValueError):
                replay.check_machine(machine[:i] + ["different"] + machine[i + 1:], sha, report, (old, new))
        with self.assertRaises(ValueError):
            replay.check_machine(machine[:6] + machine[6:8][::-1] + machine[8:], sha, report, (old, new))

        with self.assertRaisesRegex(ValueError, "CPU assignment"):
            replay.check_machine(machine[:-1] + ["4-7"], sha, report, (old, new))

    def test_early_stop_and_failed_replay(self):
        sha = "a" * 40
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for row in (f"rollout {sha} {sha} 1", f"rollout {sha} {run.RC11} 0", f"load {sha} {sha} 0"):
                (folder / "receipt").write_text(row)
                with self.subTest(row=row), self.assertRaisesRegex(ValueError, "receipt"):
                    replay.review(folder, sha)
            (folder / "receipt").write_text(f"rollout {sha} {sha} 0")
            (folder / "exit.txt").write_text("1")
            with self.assertRaisesRegex(ValueError, "failed observer"):
                replay.review(folder, sha)
