"""Reduce private profiles, then reconcile the public counts and paired schedules."""
import argparse
import json
from pathlib import Path
import re
from statistics import median
import subprocess

from bench.scale.active.report import check as check_active, metrics
from bench.scale.active.run import WAVES
from bench.scale.idle.report import check, require
from ..run import SIZE
from .compare import KINDS
from .idle import ENGINES, order

HERE = Path(__file__).parent
PHASES = ("ready", "cold", "open", "wait", "both", "closed")
OWNED = ("open", "both", "closed")


def reduce_heap(text):
    # Legacy tool row, not an exact count by size. The report can group
    # several sizes under 8216. For per-node counts use sustained/split/live.
    text = text.replace(",", "")
    total, = re.findall(r"^\s*(\d+)\s+GC Heap bytes$", text, re.M)
    arrays = re.findall(r"^\s*8216\s+(\d+)\s+System\.Byte\[\] ", text, re.M)
    wires = re.findall(r"^\s*\d+\s+(\d+)\s+Wire\s+\[Http11.dll\]", text, re.M)
    return dict(live=int(total), arrays=sum(map(int, arrays)), wires=sum(map(int, wires)))


def reduce_watch(folder):
    rows = {}
    for name in KINDS[:-1]:
        base = folder / name
        sample = json.loads((base / "record.json").read_text())
        require(sample["phase"] == "open", "expected open connections")
        text = subprocess.check_output(["dotnet-gcdump", "report", base / "live.gcdump"], text=True)
        watchers, = re.findall(r"^\s*\d+\s+(\d+)\s+WatchedStream\s+\[Http11.dll\]", text.replace(",", ""), re.M)
        rows[name] = dict(**reduce_heap(text), checked=sample["checked"], watchers=int(watchers))
    return rows


def validate_watch(rows):
    counters(rows)
    for name in KINDS[:-1]:
        t = rows[name]
        require(t["checked"] == WAVES * SIZE and t["watchers"] == t["wires"] == SIZE,
                "incomplete watcher diagnostic")
        require(t["live"] > 8216 * t["arrays"], "invalid live bytes")


def reduce_profiles(folder):
    profiles = {}
    for name in PHASES:
        base = folder / name
        text = subprocess.check_output(["dotnet-gcdump", "report", base / "live.gcdump"], text=True)
        values = reduce_heap(text)
        sample = json.loads((base / "record.json").read_text())
        expected = "open" if name in ("both", "wait") else name
        require(sample["phase"] == expected, "unexpected phase")
        values["checked"] = sample.get("checked", 0)
        if name in OWNED:
            values["owners"] = json.loads((base / "owners.json").read_text())
        profiles[name] = values
    profiles["trace"] = json.loads((folder / "natural/stats.json").read_text())
    profiles["trace"]["checked"] = json.loads((folder / "natural/record.json").read_text())["checked"]
    return profiles


def counters(value):
    if isinstance(value, dict):
        for v in value.values():
            counters(v)
    elif isinstance(value, list):
        for v in value:
            counters(v)
    else:
        require(type(value) is int and value >= 0, "invalid counter")


def validate(data):
    counters(data)
    for name in PHASES:
        t = data[name]
        expected = 0 if name == "ready" else 2 * SIZE if name == "cold" else WAVES * SIZE
        require(t["checked"] == expected, "incomplete diagnostic")
        require(t["wires"] == (0 if name in ("ready", "closed") else SIZE), "wrong session count")
        require(t["live"] > 8216 * t["arrays"] >= 0, "invalid live bytes")
        if name in OWNED:
            o = t["owners"]
            total = sum(o[k] for k in ("inputs", "outputs", "splitLines", "pooled", "other"))
            require(o["buffers"] == total == t["arrays"] and o["wires"] == t["wires"], "dump disagreement")
            require(o["receiveInputs"] <= o["inputs"] <= o["wires"] and max(o["outputs"], o["splitLines"]) <= o["wires"],
                    "impossible buffer overlap")
            require(o["sockets"] - o["disposed"] == t["wires"] + 1, "socket accounting")
    t = data["trace"]
    require(t["checked"] == SIZE * WAVES and t["eventsLost"] == 0 and
            t["starts"]["induced"] == [0, 0, 0] and len(t["starts"]["natural"]) == 3 and
            0 < t["heapBytes"]["count"] == sum(t["starts"]["natural"]) and
            t["heapBytes"]["min"] <= t["heapBytes"]["last"] <= t["heapBytes"]["max"], "incomplete natural trace")


def group(path, names, active=False):
    rows = {key: [] for key in names}
    with path.open() as stream:
        for row, key in zip(map(json.loads, stream), order(names), strict=True):
            require((row["round"], row["server"]) == key, "wrong order")
            if names == KINDS:
                require(row["clients"] == SIZE and row["status"] == "ok", "incomplete wake")
                require(all(re.fullmatch("[a-f0-9]{64}", row[k]) for k in ("app", "client", "library")),
                        "missing digest")
                (check_active if active else check)(row)
            else:
                require(row["checked"] == SIZE * 2 and min(row[k] for k in
                        ("ready_kib", "cold_kib", "warm_kib")) > 0, "incomplete quiet trial")
            rows[key[1]].append(row)
    if names == KINDS:
        ids = {}
        for name, series in rows.items():
            ids[name], = {(r["library"], r["app"]) for r in series}
        require(ids["repeat"] == ids["stock"] and len({v[0] for v in ids.values()}) == 3 and
                len({r["client"] for series in rows.values() for r in series}) == 1, "wrong controls")
    return rows


def report(folder):
    data = json.loads((folder / "profiles.json").read_text())
    validate(data)
    print("heap MiB / byte arrays in the 8216 row / sessions")
    for name in PHASES:
        t = data[name]
        print(name, round(t["live"] / 2**20, 3), t["arrays"], t["wires"])
    print("quiet PSS MiB at ready, before first GET, between GETs")
    for name, series in group(folder / "idle.jsonl", ENGINES).items():
        print(name, *(round(median(r[k + "_kib"] for r in series) / 1024, 3)
                      for k in ("ready", "cold", "warm")))
    wake(folder)
    watch = folder / "watch"
    rows = json.loads((watch / "profiles.json").read_text())
    validate_watch(rows)
    print("Linux watcher heap MiB / byte arrays in the 8216 row / sessions")
    for name, row in rows.items():
        print(name, round(row["live"] / 2**20, 3), row["arrays"], row["wires"])
    active = group(watch / "active.jsonl", KINDS, active=True)
    paused = wake(watch)
    print("active GET/s, CPU us/GET, release p99 ms, last reply PSS MiB")
    for name, series in active.items():
        for a, b in zip(series, paused[name], strict=True):
            require(all(a[k] == b[k] for k in ("app", "client", "library")), "different active build")
        columns = list(zip(*(metrics(row) for row in series)))
        print(name, *(round(median(columns[i]), 3) for i in (0, 1, 3, 9)))


def wake(folder):
    print("wake PSS MiB, CPU us/GET, release p99 ms, dispatch p99 ms, exchange p99 ms")
    rows = group(folder / "wake.jsonl", KINDS)
    for name, series in rows.items():
        samples = [(r["paused_kib"] / 1024, r["cpu_ns"] / SIZE / 1000,
                    *(r["burst"][k + "_us"][1] / 1000 for k in ("release", "dispatch", "exchange")))
                   for r in series]
        print(name, *(round(median(col), 3) for col in zip(*samples)))
        for key in ("paused_kib", "cpu_ns"):
            print(key, [round(a[key] / b[key], 3) for a, b in zip(series, rows["stock"], strict=True)])

    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, nargs="?", default=HERE)
    parser.add_argument("--reduce", action="store_true")
    args = parser.parse_args()
    if args.reduce:
        data = reduce_profiles(args.folder)
        validate(data)
        watch = reduce_watch(args.folder / "watch")
        validate_watch(watch)
        for directory, result in ((args.folder, data), (args.folder / "watch", watch)):
            with (directory / "profiles.json").open("x") as stream:
                print(json.dumps(result, indent=2), file=stream)
    report(args.folder)
