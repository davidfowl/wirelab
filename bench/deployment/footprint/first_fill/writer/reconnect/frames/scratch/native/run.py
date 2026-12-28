"""Exercise the normal 1 KiB GET path with stock controls in both positions."""
from itertools import permutations
from pathlib import Path
import sys

from ....run import collect, driver

ARMS = ("stock", "scratch", "repeat")


def schedule():
    for batch, order in enumerate(permutations(ARMS), 1):
        for arm in order:
            yield batch, 1, arm
    for batch, order in enumerate((ARMS[:2], ARMS[1::-1]), 1):
        for arm in order:
            yield batch, 1, arm + "-probe"


def files():
    return {"client"} | {arm + "/" + f for arm in ARMS[:2] for f in ("Store", "Probe", "jit/Http11.dll")}


def artifacts(root):
    return {p: driver.baseline.digest(root / p) for p in sorted(files())}


if __name__ == "__main__":
    root = Path(sys.argv[1]).resolve()
    collect(root, root, schedule(), artifacts)
