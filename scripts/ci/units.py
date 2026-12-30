"""Run every `python -m unittest` command of verify.sh by itself.

They take seconds, and the whole verification takes hours. A shared check that
changes without its unit test then fails here first. They need Lean, Vigil and
the whole Git history, but no built server.

    python3 -B -m scripts.ci.units
"""
from pathlib import Path
import re
import subprocess
import sys

# One command by itself on its line, as in verify_part.SHARED.
UNIT = re.compile(r" *(python (?:-B )?(?:-u )?-m unittest [^|&;<>\\$]+)")


def units(script):
    return [(n, m[1].split()) for n, line in enumerate(script.split("\n"), 1) if (m := UNIT.fullmatch(line))]


def run(script):
    """The lines of the commands that failed."""
    failed = []
    for n, command in units(script):
        print("+", n, *command, flush=True)
        try:
            bad = subprocess.run([sys.executable, *command[1:]], timeout=120).returncode
        except subprocess.TimeoutExpired:
            bad = "timeout"
        if bad:
            failed.append(n)
    return failed


if __name__ == "__main__":
    if failed := run(Path("verify.sh").read_text()):
        sys.exit("verify.sh lines that failed: " + ", ".join(map(str, failed)))
