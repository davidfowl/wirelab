"""Separate the first read from the writer with the checked 1 KiB client."""
import json
import os
from pathlib import Path
import sys
from unittest.mock import patch

from ...run import baseline
from ..growth.run import Growth, paced, seed

BUILDS = ("stock", "read", "writer", "both")
ARMS = (*BUILDS, "repeat", "nginx")
LANES = (4, baseline.PEERS)


def schedule(probe):
    if probe:
        for n, order in enumerate((BUILDS, BUILDS[::-1]), 1):
            for lanes in LANES:
                for arm in order:
                    yield n, lanes, arm
        return
    # Williams design. Each label occupies each position once and follows
    # each other label once across six blocks, excluding block boundaries.
    for i in range(len(ARMS)):
        for lanes in (LANES if i % 2 == 0 else LANES[::-1]):
            for offset in (0, 1, -1, 2, -2, 3):
                yield i + 1, lanes, ARMS[(i + offset) % len(ARMS)]


def artifacts(root):
    keys = ["nginx", "client"]
    for arm in BUILDS:
        keys.extend(f"{arm}/{name}" for name in ("Store", "Probe", "jit/Http11.dll"))
    return {key: baseline.digest(root / key) for key in keys}


def capture(root, mode):
    if not __debug__ or mode not in ("trials", "probe") or os.sched_getaffinity(0) != paced.SERVER:
        raise ValueError("enable assertions and reserve CPUs 0-3")
    if os.getenv("DOTNET_PROCESSOR_COUNT") != "4" or any(
            key.upper().startswith(("DOTNET_GC", "COMPLUS_GC")) for key in os.environ):
        raise ValueError("expected four processors, no GC overrides")
    pins = artifacts(root)
    for arm in BUILDS:
        client = root / arm / "client"
        if not client.exists():
            client.symlink_to("../client")
        if not client.samefile(root / "client"):
            raise ValueError("different client")
    probe = mode == "probe"
    with (root / f"{mode}.jsonl").open("x") as out, patch.object(baseline, "store", seed):
        print(json.dumps(pins), file=out, flush=True)
        for batch, lanes, arm in schedule(probe):
            print(batch, lanes, arm, flush=True)
            row = dict(batch=batch, senders=lanes, server=arm)
            build = "stock" if arm == "repeat" else arm
            folder, host = (root, "nginx") if arm == "nginx" else (root / build, "stock")
            try:
                row.update(baseline.measure(folder, host, lanes, probe, pacing=Growth))
            except Exception as error:
                print(json.dumps(dict(row, failed=type(error).__name__)), file=out, flush=True)
                raise
            print(json.dumps(row, separators=(",", ":")), file=out, flush=True)
    if artifacts(root) != pins:
        raise RuntimeError("binary changed")


if __name__ == "__main__":
    capture(Path(sys.argv[1]).resolve(), sys.argv[2])
