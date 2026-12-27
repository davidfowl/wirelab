"""Run the first-read comparison with the same sender and measurement harness as §682."""
import json
import os
from pathlib import Path
import sys

from ..conserve import run as baseline

ARMS = ("stock", "inline", "repeat")
BUILDS = ARMS[:2]


def schedule(probe):
    for batch, lanes, arm in baseline.schedule(probe):
        if arm in baseline.AOT:
            yield batch, lanes, ARMS[baseline.AOT.index(arm)]


def artifacts(root):
    pins = {"client": baseline.digest(root / "client")}
    for build in BUILDS:
        for file in ("Store", "Probe", "jit/Http11.dll"):
            key = f"{build}/{file}"
            pins[key] = baseline.digest(root / key)
    return pins


def capture(root, mode):
    if not __debug__ or mode not in ("trials", "probe") or len(os.sched_getaffinity(0)) != 4:
        raise ValueError("expected four CPUs and assertions")
    if os.getenv("DOTNET_PROCESSOR_COUNT") != "4" or any(
            k.upper().startswith(("DOTNET_GC", "COMPLUS_GC")) for k in os.environ):
        raise ValueError("expected four processors, no GC overrides")
    pins = artifacts(root)
    for build in BUILDS:
        client = root / build / "client"
        if not client.exists():
            client.symlink_to("../client")
        if not client.samefile(root / "client"):
            raise ValueError("client differs")
    probe = mode == "probe"
    with (root / f"{mode}.jsonl").open("x") as out:
        print(json.dumps(pins), file=out, flush=True)
        for batch, lanes, arm in schedule(probe):
            row = dict(batch=batch, senders=lanes, server=arm)
            print(batch, lanes, arm, flush=True)
            build = "inline" if arm == "inline" else "stock"
            try:
                # Both executables use default GC settings. Repeat reuses stock's exact file.
                row.update(baseline.measure(root / build, "stock", lanes, probe))
            except Exception as error:
                print(json.dumps(dict(row, failed=type(error).__name__)), file=out, flush=True)
                raise
            print(json.dumps(row, separators=(",", ":")), file=out, flush=True)
    if artifacts(root) != pins:
        raise RuntimeError("binary changed")


if __name__ == "__main__":
    capture(Path(sys.argv[1]).resolve(), sys.argv[2])
