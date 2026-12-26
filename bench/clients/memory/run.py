"""Keep heap observation and timing in separate launches of the same client."""
import argparse
from contextlib import contextmanager
import csv
from itertools import permutations
import json
from pathlib import Path
import select
import sys

from bench.clients import run as clients
from . import maps

STAGES = ("start", "warm", "done", "collected")
COUNTERS = ("allocated_bytes", "managed_bytes", "gen0", "gen1", "gen2", "gc_index", "heap_bytes",
            "fragmented_bytes", "committed_bytes", "compacted", "server_gc", "jit_methods", "jit_il_bytes")
PROBES = ("empty", "before", "httpclient", "defaults", "fields", "both", "workstation",
          "empty-ws", "httpclient-ws")
TIMED = ("before", "both", "copy", "workstation", "httpclient", "go")
REPEAT = ("before", "both", "copy")
COUNT = clients.CASES["small"]
MEMORY = ("round", "order", "client", "stage", "warm", "requests", "peak_kib", *COUNTERS, *maps.FIELDS)
COST = ("round", "order", "client", "requests", "seconds", "cpu_us", "rate", "origin_busy", "rss_kib", "load")


def order(names, index):
    # A balanced Latin square for the six timed clients.
    if names == REPEAT:
        return tuple(permutations(names))[index]
    if len(names) == 6:
        return [names[(index + n) % 6] for n in (0, 1, 5, 2, 4, 3)]
    offset = index * 4 % len(names)
    return names[offset:] + names[:offset]


def command(folder, name):
    if name == "go":
        return clients.CLIENTS["Go net/http"]
    kind = name.removesuffix("-ws")
    build = "workstation" if name.endswith("-ws") else (
        "before" if kind in ("empty", "httpclient", "copy") else kind)
    return ["dotnet", str(folder / build / "Clients.dll"),
            kind if kind in ("httpclient", "empty") else "wirelab"]


def line(proc):
    if not select.select([proc.stdout], [], [], 120)[0]:
        raise TimeoutError("client benchmark handshake")
    return proc.stdout.readline().strip()


@contextmanager
def origin():
    with clients.start([str(clients.HERE / "origin/origin")], clients.CORES[2:4]) as process:
        try:
            port = line(process)
            if not 0 < int(port) < 65536:
                raise ValueError("invalid origin port")
            yield process, port
        finally:
            process.kill()


def snapshots(cmd, port, empty):
    warm, count = (0, 0) if empty else (clients.WARM, COUNT)
    rows = []
    with clients.start([*cmd, port, "small", str(warm), str(count)], clients.CORES[:2]) as proc:
        try:
            for stage in STAGES:
                counters = json.loads(line(proc))
                if counters["stage"] != stage or set(counters) != {"stage", *COUNTERS}:
                    raise ValueError("unexpected probe output")
                status = Path(f"/proc/{proc.pid}/status").read_text()
                peak = int(status.split("VmHWM:")[1].split()[0])
                rows.append(dict(warm=warm, requests=count, peak_kib=peak, **counters, **maps.sample(proc.pid)))
                proc.stdin.write("\n")
                proc.stdin.flush()
            if proc.wait(10):
                raise RuntimeError("probe failed")
        finally:
            proc.kill()
    return rows


def collect(root, mode):
    timing = mode != "memory"
    names = {"memory": PROBES, "timing": TIMED, "repeat": REPEAT}[mode]
    rounds = 6 if timing else 3
    writer = csv.DictWriter(sys.stdout, fieldnames=COST if timing else MEMORY, lineterminator="\n")
    writer.writeheader()
    with origin() as (server, port):
        for i in range(rounds):
            for j, name in enumerate(order(names, i)):
                meta = dict(round=i, order=j, client=name)
                if timing:
                    data = clients.trial(command(root / "plain", name), "small", COUNT, clients.WARM, server, port)
                    writer.writerow(dict(meta, **data))
                else:
                    rows = snapshots(command(root / "probe", name), port, name.startswith("empty"))
                    for row in rows:
                        writer.writerow(dict(meta, **row))
                sys.stdout.flush()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("mode", choices=["memory", "timing", "repeat"])
    args = parser.parse_args()
    # Repeat with the origin away from the compiler. Keep both client CPUs.
    origin_cpus = 1 if args.mode == "repeat" else 2
    if not __debug__ or len(clients.CORES) < 2 + origin_cpus:
        parser.error("enable assertions and allow two CPUs for the client plus origin CPUs")
    clients.CORES = clients.CORES[-2:] + clients.CORES[:origin_cpus]
    collect(args.root.resolve(), args.mode)
