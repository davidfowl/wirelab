"""Check the same store in every ordinary process, and the runtime policy separately."""
from pathlib import Path
import sys

from ....after_drain.eof.native import report as native
from .capture import ARMS, BUILDS
from ..report import read, require

HERE = Path(__file__).parent


def validate(pins, rows, other, probes):
    require(other["client"] == pins["client"] and other["stock/Probe"] != pins["stock/Store"],
            "expected one driver and separate ordinary and diagnostic hosts")
    seen = set()
    windows = []
    for files, trials, probe in ((pins, rows, False), (other, probes, True)):
        windows.extend(native.validate(files, trials, probe=probe, seen=seen, arms=ARMS, builds=BUILDS))
    return windows


def load(root):
    result = []
    for mode in ("confirm", "probe"):
        pins, rows = read(root / f"three-{mode}.jsonl")
        if root == HERE:
            earlier, _ = read(native.HERE / f"{mode}.jsonl")
            require(pins.items() <= earlier.items(), "archived host or driver changed")
        else:
            require(pins == native.capture.artifacts(root, mode == "probe", builds=BUILDS), "build mismatch")
        result.extend((pins, rows))
    return result


def report(root):
    pins, rows, other, probes = load(root)
    windows = validate(pins, rows, other, probes)
    native.factors.replay(windows)
    native.capacity.streaks(windows)
    native.summarize(rows, ARMS)
    native.allocations(probes)
    print("Round, senders, build, Gen 0 budget in bytes, counts at end of each timed group")
    for row in probes:
        print(row["batch"], row["cycles"][0]["senders"], row["arm"], row["config"]["GCGen0MaxBudget"],
              *(g["end"]["gc"]["collections"] for g in row["cycles"]))


if __name__ == "__main__":
    report(Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else HERE)
