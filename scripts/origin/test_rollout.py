"""The capture and reader choose the pair independently of the recorded identities."""
from argparse import Namespace
import gzip
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from . import rollout


class ManagedServices(TestCase):
    def test_default_and_rc12_targets(self):
        args = Namespace(groups=[None] * 3, output=None, rss_rollup=False)
        for rc12, revisions in ((False, ["5fcf11ef", "b9923a21"]), (True, ["d994cb7c", "d51511ae"])):
            monitor = rollout.services(rc12)(args, {})
            self.assertEqual([t.record["revision"][:8] for t in monitor.targets], revisions)
            self.assertEqual(monitor.rc12, rc12)

    def test_managed_replay_rejects_a_different_pair(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        # Keep the recorded schedule and measurements. Input checks precede traffic scoring.
        report = json.loads((rollout.replay.HERE / "counted/report.json").read_bytes())
        (folder / "traffic.json.gz").write_bytes(gzip.compress(b"{}"))
        (folder / "switches.trace").write_text("")
        (folder / "capture.txt").write_text("0")
        for rc12 in (False, True):
            report["builds"] = [t.identity() for t in rollout.services(rc12).targets()]
            report["nginx"] = "wrong"
            (folder / "report.json").write_text(json.dumps(report))
            with self.assertRaisesRegex(ValueError, "wrong applications"):
                rollout.review(folder, rc12=not rc12)
            with self.assertRaisesRegex(ValueError, "wrong nginx"):
                rollout.review(folder, rc12=rc12)

    def test_rc12_requires_explicit_selection(self):
        for inputs in ("nginx output", "nginx fallback writer output"):
            for command in (inputs.split(), ["--replay", "record"]):
                for extra in ([], ["--rc12"]):
                    with patch("sys.argv", ["driver", *command, *extra]):
                        args = rollout.arguments("test", inputs)
                        self.assertEqual(args.rc12, bool(extra))
                        self.assertEqual(bool(args.replay), command[0] == "--replay")
