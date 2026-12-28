"""Collect the four reuse schedules from the verdict-matched Rattle adapter."""
from filecmp import cmp
from pathlib import Path
import sys

from tests.framing.reuse.run import record


def capture(output):
    binary = Path(__file__).resolve().parents[1] / "bazel-bin/reuse_marks"
    if not cmp(binary, binary.with_suffix(".verdict"), shallow=False):
        raise ValueError("reuse_marks differs from its native verdict")
    marks = record("rattle", [str(binary)])
    output.write_text("-- Native Rattle, tests/framing/reuse schedules, CLOCK_MONOTONIC ns.\n"
                      + "\n".join(marks) + "\n")


if __name__ == "__main__":
    capture(Path(sys.argv[1]))
