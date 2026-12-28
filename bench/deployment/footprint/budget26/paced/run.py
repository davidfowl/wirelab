"""Paced 1 KiB replies on separate CPUs. Preserve the original client clock."""
import json
import os
from pathlib import Path
import sys
from unittest.mock import patch

from ..run import SETTINGS
from ...first_fill import run
from ...first_fill.paced.clocks import INTERVAL_NS
from ...first_fill.writer.growth.run import Growth, seed
from ...report import require

base = run.baseline


def schedule(probe):
    for n, lanes, server in run.schedule(probe, nginx=True):
        yield n, lanes, "combined2" if server == "inline" else server


def artifacts(root):
    paths = {"client": root / "client", "nginx": root / "nginx"}
    for variant in ("stock", "combined"):
        for kind, exe in (("ordinary", "Store"), ("probe", "Probe")):
            folder = root / f"{variant}-{kind}"
            paths[f"{variant}/{exe}"] = folder / "app/Store"
            library = folder / "Http11.dll"
            if kind == "probe":
                require(paths[f"{variant}/Http11.dll"].read_bytes() == library.read_bytes(), "library mismatch")
            else:
                paths[f"{variant}/Http11.dll"] = library
    return {k: base.digest(path) for k, path in paths.items()}


def bucket(deadline, gate, start, sent, end):
    if gate > deadline:
        return 0
    if start > deadline:
        return 1
    if sent > deadline:
        return 2
    return 3 if end > deadline else 4


def progress(trace, lanes):
    # The Go client uses every lanes-th entry on a single serial sender.
    records = []
    for index, (gate, group) in enumerate(zip(trace["released_ns"], trace["waves"], strict=True), 1):
        deadline = index * INTERVAL_NS
        counts = [0] * 5
        blocked = 0
        for i, (start, sent, end) in enumerate(group):
            require(gate <= start <= sent <= end, "client clock order")
            k = bucket(deadline, gate, start, sent, end)
            counts[k] += 1
            if k == 1 and i >= lanes and group[i-lanes][2] > deadline:
                blocked += 1
        records.append([*counts, blocked])
    return records


class Pacing(Growth):
    def __init__(self, lanes):
        self.lanes = lanes

    def summarize(self, trace, size, waves, delta):
        return dict(progress=progress(trace, self.lanes), **super().summarize(trace, size, waves, delta))


def capture(root, mode):
    require(__debug__ and mode in ("trials", "probe") and os.sched_getaffinity(0) == {0, 1, 2, 3}
            and os.getenv("DOTNET_PROCESSOR_COUNT") == "4", "four processors, CPU set and assertions")
    require(not any(k.upper().startswith(("DOTNET_GC", "COMPLUS_", "MALLOC_", "LD_PRELOAD"))
                    for k in os.environ), "runtime overrides")
    pins = artifacts(root)
    probe = mode == "probe"
    for name in ("stock", "combined"):
        folder = root / name
        folder.mkdir(exist_ok=True)
        for entry, target in (("Store", f"{name}-ordinary/app/Store"),
                              ("Probe", f"{name}-probe/app/Store"), ("client", "client")):
            link = folder / entry
            if not link.exists():
                link.symlink_to(root / target)
            require(link.samefile(root / target), "wrong executable")
    with (root / f"{mode}.jsonl").open("x") as out, patch.object(base, "store", seed):
        print(json.dumps(pins), file=out, flush=True)
        for n, lanes, arm in schedule(probe):
            print(n, lanes, arm, flush=True)
            variant = "combined" if arm == "combined2" else "stock"
            folder, host = (root, arm) if arm == "nginx" else (root / variant, "stock")
            settings = {"DOTNET_" + k: hex(v) for k, v in SETTINGS.get(arm, {}).items()}
            row = dict(batch=n, senders=lanes, server=arm, settings=settings)
            try:
                with patch.dict(os.environ, settings):
                    row.update(base.measure(folder, host, lanes, probe, pacing=Pacing(lanes)))
            except Exception as exc:
                print(json.dumps(dict(row, failed=type(exc).__name__)), file=out, flush=True)
                raise
            print(json.dumps(row, separators=(",", ":")), file=out, flush=True)
    require(artifacts(root) == pins, "changed artifacts")


if __name__ == "__main__":
    os.umask(0o077)
    capture(Path(sys.argv[1]).resolve(), sys.argv[2])
