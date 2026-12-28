"""Run application checks on both diagnostic executables before arming them."""
from pathlib import Path
import sys

from ..check import PORT, board, child, jobs, port_lock, ready, replacement
from .capture import ARMS, require


def check(root):
    require(__debug__, "enable application assertions")
    for arm in ARMS[:2]:
        binary = root / f"{arm}-ordinary" / "app/Apps"
        with port_lock(PORT), child([binary, str(PORT), "1024"]) as proc:
            ready(proc)
            board(PORT)
            replacement(PORT)
            jobs(PORT)
            require(proc.poll() is None, "server exited during checks")
            print(arm, "passed task board, revision replacement and job monitor")


if __name__ == "__main__":
    check(Path(sys.argv[1]).resolve())
