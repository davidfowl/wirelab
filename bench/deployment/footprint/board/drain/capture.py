"""Revisit the cost of close, changing only the capacity of the first drain read."""
from contextlib import contextmanager
from itertools import permutations
import os
from pathlib import Path
import re
import resource
import sys
from unittest.mock import patch

from ..nginx import capture as shared
from ..nginx.capture import base, board, require, run
from ..nginx.phases.capture import cycle

HERE = Path(__file__).parent
ARMS = ("stock", "small", "repeat")
SMALL = "0ca9bcf7b91d810de09abd85cd226e1635e66707f3ae81be5be08e1cfad0e857"


def schedule():
    for batch, order in enumerate(permutations(ARMS), 1):
        for arm in order:
            yield batch, arm


def validate(pins, probe=False, *, builds=ARMS[:2]):
    require(not probe and builds == ARMS[:2], "ordinary boards only")
    expected = {"client"}
    for arm, library in zip(builds, (board.LIBRARY, SMALL), strict=True):
        expected.update((arm + "/Apps.dll", arm + "/Http11.dll", run.key(arm, False)))
        require(pins.get(arm + "/Http11.dll") == library and
                pins.get(arm + "/Apps.dll") == board.HOSTS["stock", "ordinary"], "compiler inputs")
    require(pins.keys() == expected and len(set(pins.values())) == len(expected) - 1
            and all(re.fullmatch("[0-9a-f]{64}", h) for h in pins.values()), "builds")


def artifacts(root):
    with patch.object(board, "ARMS", ARMS), patch.object(board, "validate", validate):
        return board.artifacts(root)


@contextmanager
def application(root, arm):
    variant = "stock" if arm == "repeat" else arm
    app = root / f"{variant}-ordinary" / "app/Apps"
    with base.port_lock(base.PORT), base.run.child([app, str(base.PORT), "1024"]) as proc:
        base.run.ready(proc)
        yield proc, base.identity(proc.pid)


if __name__ == "__main__":
    os.umask(0o077)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    with (patch.object(shared, "artifacts", artifacts), patch.object(shared, "schedule", schedule),
          patch.object(shared, "application", application)):
        shared.capture(Path(sys.argv[1]).resolve(), cycle)
