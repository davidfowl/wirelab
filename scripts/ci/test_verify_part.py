import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase

from .verify_part import SECONDS, machines, part, shared

SCRIPT = (Path(__file__).parents[2] / "verify.sh").read_text()
SMALL = """set -euo pipefail
echo start
python -u evidence/check-one.py
if true; then
  python -B -u evidence/check-two.py "${1:-native}"
fi
python evidence/check-three.py > out
python evidence/check-four.py && echo more
bash evidence/check-five.sh
echo end
"""
# In place of Python, name the script and fail in the second.
PYTHON = """#!/usr/bin/env bash
for a; do case $a in evidence/*) echo "ran $a"; [[ $a != *two* ]]; exit;; esac; done
"""


class Parts(TestCase):
    def test_every_command_runs(self):
        lines = SCRIPT.split("\n")
        once = set(shared(SCRIPT))
        self.assertGreater(len(once), 100)
        for of in (1, 2, 3):
            parts = [part(SCRIPT, i + 1, of).split("\n") for i in range(of)]
            for n, line in enumerate(lines):
                self.assertEqual(sum(p[n] == line for p in parts), 1 if n in once else of, line)
            for p in parts:
                self.assertEqual(len(p), len(lines))

    def test_long_checks_are_spread(self):
        """By turn, one machine once had an hour and a half more than another."""
        lines = SCRIPT.split("\n")
        load, known = [0, 0, 0], set()
        for n, machine in machines(SCRIPT, 3).items():
            command = lines[n].split("evidence/")[1].strip()
            load[machine] += SECONDS.get(command, 0)
            known.add(command)
        self.assertEqual(set(SECONDS) - known, set(), "verify.sh no longer runs these")
        self.assertLess(max(load) - min(load), 600)

    def test_each_runner_installs_blood_before_reading_its_policy(self):
        install = "python -u evidence/check-blood-repeat.py --install"
        policy = "src/blood/wire policy > ../scratch/blood-modes"
        for i in range(1, 4):
            with self.subTest(runner=i):
                lines = part(SCRIPT, i, 3).splitlines()
                self.assertEqual(lines.count(install), 1)
                self.assertLess(lines.index(install), lines.index(policy))

    def test_only_a_command_alone_on_its_line_is_shared(self):
        self.assertEqual(shared(SMALL), [2, 4])

    def test_parts_are_valid_shell(self):
        for keep_going in (False, True):
            text = part(SCRIPT, 2, 3, keep_going)
            subprocess.run(["bash", "-n"], input=text, text=True, check=True)

    def run_part(self, *args):
        with TemporaryDirectory() as folder:
            python = Path(folder, "python")
            python.write_text(PYTHON)
            python.chmod(0o755)
            Path(folder, "evidence").mkdir()
            Path(folder, "evidence/check-five.sh").touch()
            return subprocess.run(["bash", "-c", part(SMALL, *args)], text=True, capture_output=True, cwd=folder,
                                  env=dict(os.environ, PATH=f"{folder}:{os.environ['PATH']}"))

    def test_a_failure_stops_the_part_that_has_it(self):
        first, second = self.run_part(1, 2), self.run_part(2, 2)
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertIn("ran evidence/check-one.py", first.stdout)
        self.assertNotIn("check-two", first.stdout)
        self.assertNotEqual(second.returncode, 0)
        self.assertNotIn("check-one", second.stdout)
        self.assertIn("ran evidence/check-two.py", second.stdout)
        self.assertNotIn("check-four", second.stdout)

    def test_keep_going_names_the_line_and_still_fails(self):
        run = self.run_part(2, 2, True)
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("5: python -B -u evidence/check-two.py", run.stdout.split("FAILED line ")[1].split("\n")[0])
        self.assertIn("1 failed", run.stdout)
        self.assertIn("end\n", run.stdout)
        whole = part(SMALL, 2, 2, True).split("\n")
        self.assertEqual(whole[4], SMALL.split("\n")[4])

    def test_refuses_what_it_does_not_know(self):
        for args in ((SMALL, 0, 3), (SMALL, 4, 3), ("echo no strict mode\n", 1, 3)):
            with self.assertRaises(ValueError):
                part(*args)
