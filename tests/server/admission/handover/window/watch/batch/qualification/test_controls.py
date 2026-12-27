"""Run both final-poll checks on the generated candidate and challenge their inputs."""
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from . import build, controls
from ..build import probe


class Qualification(unittest.TestCase):
    def test_disposable(self):
        with TemporaryDirectory() as folder:
            root = Path(folder) / "watch"
            build.prepare(root)
            controls.install(root)
            tests = "tests.server.admission.handover.window.watch.test_watch.WatchTests"
            command = [sys.executable, "-B", "-m", "unittest",
                       tests + ".test_patch_leaves_final_poll_alone",
                       tests + ".test_refill_keeps_final_poll"]
            subprocess.run(command, cwd=root, check=True)
            old = root / Path(__file__).relative_to(build.ROOT).with_name("room.original")
            room = root / "src/blood/room.blood"
            baseline = old.read_text()
            bypass = probe.change(room.read_text(), "if ready_now(guest.peer)", "if false")
            for file, broken in ((old, baseline + "\n"), (room, baseline), (room, bypass)):
                saved = file.read_text()
                file.write_text(broken)
                result = subprocess.run(command, cwd=root, text=True, capture_output=True)
                self.assertEqual(result.returncode, 1)
                self.assertIn("AssertionError", result.stderr)
                file.write_text(saved)
            checker = (build.ROOT / "evidence/check-idle-slots.py").read_text()
            self.assertEqual(controls.adapt(checker, baseline, baseline), checker)
            with self.assertRaisesRegex(ValueError, "unknown watcher"):
                controls.adapt(checker, baseline, bypass)
