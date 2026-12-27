"""Compare Native AOT stores with a second driver that adds a 1 KiB field."""
import argparse
import json
from pathlib import Path
import re
from statistics import median
import subprocess

from bench.deployment.run import SIZE, digest, launch
from bench.scale.active.report import check, metrics
from bench.scale.active.run import measure
from bench.scale.idle.report import require
from ..run import orders
from .build import ARMS, ROOT

HERE = Path(__file__).parent


def prepare(work):
    source = (ROOT / "bench/scale/active/main.go").read_text()
    end = r'+ address + "\r\n\r\n")'
    require(source.count(end) == 1, "review GET")
    longer = r'+ address + "\r\nX-Pad: ' + 'x' * 1024 + r'\r\n\r\n")'
    padding = work / "header.go"
    padding.write_text(source.replace(end, longer))
    subprocess.run(["go", "build", "-o", work / "padded", padding], check=True)
    for name in ARMS:
        folder = work / "aot" / name
        folder.mkdir(parents=True)
        (folder / "native").symlink_to(work / "publish" / name)


def plan():
    for i, order in enumerate(orders(), 1):
        for field in ([0, 1024] if i % 2 else [1024, 0]):
            for name in order:
                yield i, field, ("small" if name == "lazy" else name)


def collect(work, output):
    clients = {0: work / "sources/stock/active", 1024: work / "padded"}
    with output.open("x") as stream:
        for i, field, name in plan():
            folder = work / "aot" / ("stock" if name == "repeat" else name)
            binary = folder / "native/Store"
            client = clients[field]
            pair = digest(binary), digest(client)
            with launch(folder, "aot") as (proc, port, _):
                row = measure(proc, client, port, SIZE, "C#")
            require(pair == (digest(binary), digest(client)), "build changed")
            row.update(round=i, pad=field, server=name, clients=SIZE, store=pair[0], driver=pair[1])
            print(json.dumps(row, separators=(",", ":")), file=stream, flush=True)
            print(i, field, name, row["status"], flush=True)


def verify(work):
    from comparison.boundary import run as boundary
    from ...check import suffix
    with (work / "aot.jsonl").open() as stream:
        rows = list(map(json.loads, stream))
    report(rows)
    sequences = boundary.histories()
    for name in ARMS:
        folder = work / "aot" / name
        binary = digest(folder / "native/Store")
        require({r["store"] for r in rows if r["server"] == name} == {binary}, "different executable")
        with launch(folder, "aot") as (_, port, _):
            suffix(port)
            boundary.check_pipeline("C#", port)
            boundary.check_replacement("C#", port)
            boundary.check_lengths("C#", port)
            for history in sequences:
                boundary.check_history(port, history)
        print(name, "passed suffix, pipeline, replacement, lengths and", len(sequences), "histories")


def report(rows):
    drivers, stores, series = {}, {}, {}
    for record, key in zip(rows, plan(), strict=True):
        i, pad, name = key
        require((record["round"], record["pad"], record["server"]) == key, "wrong schedule")
        require(record["status"] == "ok" and record["clients"] == SIZE, "incomplete launch")
        check(record)
        for ids, k, field in ((drivers, pad, "driver"), (stores, name, "store")):
            value = record[field]
            require(re.fullmatch("[0-9a-f]{64}", value) and ids.setdefault(k, value) == value,
                    "changed binary")
        series.setdefault((pad, name), []).append(record)
    require(stores["stock"] == stores["repeat"] != stores["small"] and
            drivers[0] != drivers[1024], "wrong controls")
    print("pad reader GET/s CPU-us p99-ms dispatch-ms exchange-ms end-MiB")
    for (pad, name), group in sorted(series.items()):
        cols = list(zip(*(metrics(t) for t in group)))
        print(pad, name, *(round(median(cols[i]), 2) for i in (0, 1, 3, 4, 5, 9)))
    for pad in drivers:
        times = zip(*(series[pad, name] for name in ("stock", "small", "repeat")), strict=True)
        print(pad, "paired CPU ratios",
              [round(2*b["cpu_ns"]/(a["cpu_ns"]+c["cpu_ns"]), 3) for a, b, c in times])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prepare", type=Path)
    parser.add_argument("--capture", type=Path)
    parser.add_argument("--check", type=Path)
    args = parser.parse_args()
    if args.check:
        if not __debug__:
            parser.error("reply checks require assertions")
        verify(args.check.resolve())
    elif args.prepare:
        prepare(args.prepare.resolve())
    else:
        root = args.capture.resolve() if args.capture else HERE
        path = root / "aot.jsonl"
        if args.capture:
            if not __debug__:
                parser.error("reply checks require assertions")
            collect(root, path)
        with path.open() as stream:
            report(map(json.loads, stream))
