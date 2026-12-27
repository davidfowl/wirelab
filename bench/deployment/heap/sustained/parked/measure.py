"""Use the same public C# store and GC reader on every parked session variant."""
import argparse
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from bench.csharp.idle_buffers.capacity.run import measure
from bench.deployment.heap.capture import collect
from bench.deployment.heap.sustained.run import checks, orders
from bench.deployment.run import digest
from .build import ARMS

HERE = Path(__file__).resolve().parent
READER = HERE.parent / "split/live/bin/Release/net11.0/Live.dll"


def profile(work, output):
    # Never save dumps, node addresses or arbitrary type names in the report.
    rows = {}
    for name in ARMS:
        root = work / "sources" / name
        checks(root)
        with TemporaryDirectory(dir=work) as directory:
            base = Path(directory)
            collect(root, base, "open", False)
            rows[name] = reduced(root, base)
    with output.open("x") as stream:
        print(json.dumps(rows, indent=2), file=stream)


def reduced(root, base):
    row = json.loads(subprocess.check_output(["dotnet", READER, base / "live.gcdump"]))
    sample = json.loads((base / "record.json").read_text())
    if sample["phase"] != "open":
        raise ValueError("expected open sockets")
    row.update(checked=sample["checked"], library=digest(root / "jit/Http11.dll"),
               app=digest(root / "jit/Store.dll"), client=digest(root / "active"))
    return row


def schedule():
    for number, order in enumerate(orders(), 1):
        for size in ((3, 65536) if number % 2 else (65536, 3)):
            for name in order:
                yield number, size, ("split" if name == "lazy" else name)


def prompt(work, path):
    cpus = sorted(os.sched_getaffinity(0))[:4]
    if len(cpus) != 4:
        raise ValueError("expected four available CPUs")
    with path.open("x") as stream:
        for number, size, name in schedule():
            print(number, size, name, flush=True)
            binary = work / ("stock" if name == "repeat" else name) / "publish"
            def identity():
                return dict(library=digest(binary / "Http11.dll"), app=digest(binary / "Probe.dll"),
                            client=digest(work / "load"))
            ids = identity()
            row = measure(work, name, size, cpus)
            if identity() != ids:
                raise ValueError("build changed during capture")
            row.update(round=number, size=size, server=name, **ids)
            print(json.dumps(row, separators=(",", ":")), file=stream, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("probe", choices=("prompt", "profile"))
    args = parser.parse_args()
    if not __debug__:
        parser.error("reply checks require assertions")
    os.umask(0o077)
    folder = args.work.resolve()
    if args.probe == "prompt":
        prompt(folder, folder / "prompt.jsonl")
    else:
        profile(folder, folder / "profiles.json")
