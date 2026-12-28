"""Compare normal idle EOF against two launches of the same stock binary."""
from itertools import permutations
from pathlib import Path
import sys

from ..run import collect, driver

ARMS = ("stock", "idle", "repeat")
COUNTS = (1, 7)


def schedule():
    for batch, order in enumerate(permutations(ARMS), 1):
        for count in COUNTS if batch % 2 else COUNTS[::-1]:
            for arm in order:
                yield batch, count, arm
    for batch, order in enumerate((ARMS[:2], ARMS[1::-1]), 1):
        for count in COUNTS if batch == 1 else COUNTS[::-1]:
            for arm in order:
                yield batch, count, arm + "-probe"


def artifacts(root):
    paths = ["client"] + [arm + "/" + file for arm in ARMS[:2]
                          for file in ("Store", "Probe", "jit/Http11.dll")]
    return {path: driver.baseline.digest(root / path) for path in paths}


if __name__ == "__main__":
    root = Path(sys.argv[1]).resolve()
    collect(root, root, schedule(), artifacts)
