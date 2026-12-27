"""Check isolation between the native and compatibility matrices."""
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from .run import checks, collect, workloads


class RunTest(unittest.TestCase):
    def test_native_commands(self):
        root = Path("builds")
        self.assertEqual(len(list(checks(root, "native"))), 13)
        jobs = list(workloads(root, "native", False))
        self.assertEqual(len(set(path for path, _ in jobs)), 8)
        for path, args in jobs:
            self.assertNotIn("--compat", args)
            self.assertNotIn("--smoke", args)
            if path.parent.name != "lifetime":
                self.assertIn("native", args)
                self.assertIn("128" if path.stem in ("mixed", "pipeline") else "64", args)

    def test_failed_measurement_is_not_published(self):
        def fail(args, *, check, stdout=None):
            self.assertTrue(check)
            if stdout is not None:
                stdout.write("partial")
                raise subprocess.CalledProcessError(1, args)

        with TemporaryDirectory() as tmp, patch.object(subprocess, "run", side_effect=fail):
            root = Path(tmp)
            (root / "storage").mkdir()
            with self.assertRaises(subprocess.CalledProcessError):
                collect(root, "native", False, False)
            self.assertEqual(list((root / "storage").iterdir()), [])

    def test_existing_sample_is_preserved(self):
        with TemporaryDirectory() as tmp, patch.object(subprocess, "run") as launch:
            root = Path(tmp)
            (root / "lifetime").mkdir()
            existing = root / "lifetime/serial.csv"
            existing.write_text("saved")
            with self.assertRaises(FileExistsError):
                collect(root, "native", False, False)
            self.assertEqual(existing.read_text(), "saved")
            self.assertFalse(any("stdout" in call.kwargs for call in launch.call_args_list))
