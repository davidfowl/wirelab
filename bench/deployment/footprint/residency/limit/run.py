"""Measure the same Native AOT executable with a child-only GC heap budget."""
from contextlib import contextmanager, ExitStack
from itertools import permutations
import os
from pathlib import Path
import sys
from unittest.mock import patch

from ..run import artifacts, baseline, driver, turnover
from . import config

ARMS = ("stock", "limit", "repeat")
COUNTS = (1, 7)
start = baseline.host
key = driver.key


def schedule():
    # Check the startup configuration, then finish the probes before timing.
    for batch, order in enumerate((ARMS[:2], ARMS[1::-1]), 1):
        for count in COUNTS if batch == 1 else COUNTS[::-1]:
            for arm in order:
                yield batch, count, arm + "-probe"
    for batch, order in enumerate(permutations(ARMS), 1):
        for count in COUNTS if batch % 2 else COUNTS[::-1]:
            for arm in order:
                yield batch, count, arm


@contextmanager
def host(folder, label, probe):
    limited = folder.name == "limit"
    if label != "stock" or folder.name not in ARMS[:2]:
        raise ValueError("unexpected server")
    with ExitStack() as stack:
        # The driver, including the client it spawns, keeps its original
        # environment. Only the server inherits the selected setting.
        with patch.dict(os.environ, config.ENV if limited else {}):
            proc, settings = stack.enter_context(start(folder.parent / "stock", label, probe))
        if probe:
            config.check(settings, limited)
        yield proc, settings


def binary(arm):
    return key(arm.replace("limit", "stock"))


if __name__ == "__main__":
    root = Path(sys.argv[1]).resolve()
    with patch.object(baseline, "host", host), patch.object(driver, "key", binary):
        turnover.collect(root, root, schedule(), artifacts)
