"""Time stock apps separately from private diagnostic captures."""
import json
import os
from pathlib import Path
import sys

from .. import run
from ..accepts import heap, timing


def capture(root, mode):
    if mode == "timing":
        timing.build_close(root)
        source = timing
    elif mode == "heap":
        source = heap
    else:
        raise ValueError("choose heap or timing")
    with (root / f"{mode}.jsonl").open("x") as out:
        for case in source.order():
            if source is heap:
                batch, arm, peers = case
                arm = "args" if arm == "four" else arm
                row = dict(run.measure(root / arm, batch, "jit-probe", peers, 1024), policy=arm)
            else:
                batch, workload, arm = case
                row = timing.measure(root, batch, workload, "args" if arm == "four" else arm)
            print(batch, row["policy"], row.get("case", row.get("peers")), flush=True)
            print(json.dumps(row, separators=(",", ":")), file=out, flush=True)


if __name__ == "__main__":
    os.umask(0o077)
    if not __debug__ or len(os.sched_getaffinity(0)) != 4 or os.getenv("DOTNET_PROCESSOR_COUNT") != "4":
        raise ValueError("use assertions and four CPUs")
    if any(k.upper().startswith(("DOTNET_GC", "COMPLUS_GC")) for k in os.environ):
        raise ValueError("unset collector overrides")
    capture(Path(sys.argv[1]).resolve(), sys.argv[2])
