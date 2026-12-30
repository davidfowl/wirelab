from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
import subprocess

from .units import run, units

SCRIPT = (Path(__file__).parents[2] / "verify.sh").read_text()


class Units(TestCase):
    def test_every_command_is_found(self):
        # A command written another way would be left out without a word.
        written = [n for n, line in enumerate(SCRIPT.split("\n"), 1) if "-m unittest" in line]
        self.assertEqual([n for n, _ in units(SCRIPT)], written)
        self.assertTrue(written)

    def test_every_failure_is_reported(self):
        script = "echo\npython -m unittest a\n  python -B -m unittest b c\npython -m unittest d\npython -m unittest e"
        results = [subprocess.CompletedProcess([], 0), subprocess.CompletedProcess([], 1),
                   subprocess.TimeoutExpired([], 120), subprocess.CompletedProcess([], 0)]
        with redirect_stdout(StringIO()), patch("subprocess.run", side_effect=results) as ran:
            self.assertEqual(run(script), [3, 4])
        self.assertEqual(ran.call_args_list[1].args[0][1:], ["-B", "-m", "unittest", "b", "c"])
