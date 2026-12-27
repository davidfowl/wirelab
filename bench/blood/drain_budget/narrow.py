"""Hold phase at 20 ms and compare cases without two returning owners."""
import os
from pathlib import Path
import sys

from ..drain_clock.qualify import emit, passed, require, wave


def cases():
    first = [("ack", 20, 0), ("fifo", 20, 0), ("fifo", 20, 1), ("ack", 20, 1)]
    return first + first[::-1]


if __name__ == "__main__":
    require(__debug__ and os.sched_getaffinity(0) == {0, 1}, "CPUs 0,1")
    failed = False
    for point in cases():
        row = wave(Path(sys.argv[1]).resolve(), point)
        emit(row)
        failed |= not passed(row)
    sys.exit(int(failed))
