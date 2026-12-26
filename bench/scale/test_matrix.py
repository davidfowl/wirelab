from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from . import matrix


class MatrixTests(unittest.TestCase):
    @patch.object(matrix.subprocess, "run")
    def test_capture_and_replay_the_same_series(self, run):
        run.return_value.returncode = 0
        with TemporaryDirectory() as tmp:
            folder = Path(tmp) / "fresh"
            matrix.capture(folder, "go-origin", "nginx")
            captured = [Path(call.kwargs["stdout"].name) for call in run.call_args_list]
            self.assertEqual(len(set(captured)), 6)
            with self.assertRaises(FileExistsError):
                matrix.capture(folder, "go-origin", "nginx")
            run.reset_mock()
            matrix.replay(folder)
            files = [arg for call in run.call_args_list for arg in call.args[0] if isinstance(arg, Path)]
            self.assertCountEqual(files, captured)

    @patch.object(matrix.subprocess, "run")
    def test_reports_continue_after_failure(self, run):
        run.return_value.returncode = 1
        with self.assertRaisesRegex(SystemExit, "active.report.*requests.report"):
            matrix.replay(Path("missing"))
        self.assertEqual(run.call_count, 4)
