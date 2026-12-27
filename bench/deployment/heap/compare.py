"""Keep the checked 1,000-peer wake workload separate from heap collection."""
import argparse
import json
from pathlib import Path

from bench.scale.active.run import measure
from bench.scale.idle.run import burst
from bench.scale.run import store
from ..run import SIZE, fingerprints, launch
from .idle import order

KINDS = ("stock", "wait", "both", "repeat")


def builds(folder):
    versions = {name: fingerprints(folder / name) for name in KINDS[:-1]}
    if len({b["jit/Http11.dll"] for b in versions.values()}) != 3:
        raise ValueError("expected three different library builds")
    return versions


def capture(folder, path, active=False):
    before = builds(folder)
    with path.open("x") as stream:
        for number, name in order(KINDS):
            key = "stock" if name == "repeat" else name
            files = before[key]
            root = folder / key
            row = dict(round=number, server=name, clients=SIZE, library=files["jit/Http11.dll"],
                       app=files["jit/Store.dll"], client=files["active"])
            with launch(root, "shared") as (proc, port, pids):
                if active:
                    row.update(measure(proc, root / "active", port, SIZE, "C#"))
                else:
                    store(port, bytes(range(3)))
                    burst(row, root / "active", port, pids)
                if proc.poll() is not None:
                    raise RuntimeError("store exited")
            print(json.dumps(row, separators=(",", ":")), file=stream, flush=True)
    if builds(folder) != before:
        raise RuntimeError("build changed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("builds", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--active", action="store_true")
    args = parser.parse_args()
    if not __debug__:
        parser.error("the PUT check requires assertions")
    capture(args.builds, args.output, args.active)
