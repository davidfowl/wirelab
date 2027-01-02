"""Control the outer evidence independently of the traffic and queue replay tests."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from . import review

SHA = "a" * 40
NGINX = "a5a41b9efc9be2d523c9a044966d0aefa6a9bc0df4981c00646036667e512140"


class ServiceReview(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.out = self.root / "service"
        self.out.mkdir()
        self.old, self.new = review.run.targets()
        for port, target in ((8100, self.old), (8101, self.new), (8102, self.old)):
            (self.out / f"{port}.sha256").write_text("".join(
                f"{digest}  ./{Path(name).name}\n" for name, digest in target.record["files"].items()))
        (self.root / "receipt").write_text(f"rollout {SHA} {SHA} 0\n")
        (self.out / "capture.txt").write_text("0\n")
        (self.out / "exit.txt").write_text("0 0\n")
        self.prepare("managed-rc12")

    def prepare(self, mode):
        (self.root / "machine.txt").write_text("\n".join([
            "azure-rollout", SHA, "kernel", "CPU(s): 4", review.run.RC11, review.run.RC12,
            f"{NGINX}  /tmp/nginx/objs/nginx", f"{self.old.digest}  /srv/wirelab/RC11_ZIP.zip",
            f"{self.new.digest}  /srv/wirelab/RC12_ZIP.zip", f"workload={mode}"]))
        (self.out / "machine.txt").write_text("\n".join([
            f"{SHA} {mode}", "vm_size=Standard_D4s_v7", "systemd 255", "kernel",
            "Microsoft.AspNetCore.App 11.0.1 [path]", "Microsoft.NETCore.App 11.0.1 [path]",
            self.new.digest, review.edge.fingerprint(review.HERE / "service.py"),
            review.edge.fingerprint(review.HERE / "wirelab-origin@.service"),
            "nsenter cgroup-v2 matched", self.old.digest, NGINX]))

    def test_both_replays_must_match(self):
        for mode, owner, method, name, trace in (
                ("managed-rc12", review.rollout, "review", "report.json", "service.trace"),
                ("queue-rc12", review.queued_switch, "check", "queue.json", "queue.trace")):
            self.prepare(mode)
            report = dict(nginx=NGINX)
            (self.out / name).write_text(json.dumps(report))
            with patch.object(owner, method, return_value="marks\n") as replay, redirect_stdout(StringIO()):
                (self.out / trace).write_text("marks\n")
                review.check(self.root, SHA, mode)
                replay.assert_called_once_with(report if name == "queue.json" else self.out, rc12=True)
                (self.out / trace).write_text("different\n")
                with self.assertRaisesRegex(ValueError, "trace"):
                    review.check(self.root, SHA, mode)

    def test_no_credit_for_partial_cleanup_or_different_inputs(self):
        for file, old, new in (
                ("receipt", SHA, "b" * 40), ("receipt", " 0", " 1"),
                ("service/exit.txt", "0 0", "0 1"), ("service/exit.txt", "0 0", "1 0"),
                ("service/capture.txt", "0", "1"), ("machine.txt", "managed-rc12", "queue-rc12"),
                ("machine.txt", review.run.RC11, review.run.RC12), ("machine.txt", NGINX, "c" * 64),
                ("service/machine.txt", "D4s_v7", "D4s_v5"),
                ("service/machine.txt", self.new.digest, self.old.digest),
                ("service/machine.txt", "nsenter cgroup-v2 matched", "unavailable"),
                ("service/8102.sha256", "./Probe.dll", "./other.dll")):
            path = self.root / file
            contents = path.read_text()
            self.assertIn(old, contents)
            path.write_text(contents.replace(old, new))
            with self.subTest(file=file, change=new), self.assertRaises(ValueError):
                review.inputs(self.root, SHA, "managed-rc12", NGINX)
            path.write_text(contents)
