"""Two diagnostic store processes. Exclude counter snapshots from CPU clocks."""
import argparse
import json
from pathlib import Path
from subprocess import PIPE

from bench.csharp.cpu.runnable.clocks import attribute, snapshot
from bench.csharp.stack_pair.run import CLIENT
from bench.library import memory, process_clock
from bench.scale.copy_path.run import line, PATH, PORTS, SENDERS, store
from bench.scale.run import SPARE
from conformance.run import child
from tests.interop import port_lock
from .build import digest
from .control import check, parse, pins

PORT = PORTS["C#"]
WARM, COUNT = 5000, 10000
SIZES = (3, 65536)


def sample(server):
    server.stdin.write("sample\n")
    server.stdin.flush()
    return parse(line(server))


def delta(row):
    start, end = row["start"], row["end"]
    check(start)
    check(end)
    if start.keys() != end.keys():
        raise ValueError("changed counter schema")
    counts = {k: end[k] - start[k] for k in start}
    check(counts, 0)
    return counts


def measure(root, client, size):
    cmd = ["dotnet", str(root / "Store.dll"), str(PORT), str(SENDERS + SPARE)]
    driver = [str(client), str(PORT), PATH, *map(str, (size, SENDERS, SENDERS, WARM, COUNT))]
    with port_lock(PORT), child(cmd, PORT, stdin=PIPE, stdout=PIPE, text=True) as server, server.stdin:
        if line(server) != "ready":
            raise ValueError("server startup")
        store(PORT, (bytes(range(256)) * (1 + size // 256))[:size])
        with child(driver, PORT, stdin=PIPE, stdout=PIPE, text=True) as peer, peer.stdin:
            if line(peer) != "ready":
                raise ValueError("driver warmup")
            start = sample(server)
            pids = [server.pid, peer.pid]
            clocks = [process_clock(pid) for pid in pids]
            before = [snapshot(pid) for pid in pids]
            pss = [memory(server.pid, "smaps_rollup", "Pss")]
            begin = [c() for c in clocks]
            peer.stdin.write("go\n")
            peer.stdin.flush()
            reply = line(peer)
            totals = [c() - t for c, t in zip(clocks, begin, strict=True)]
            pss.append(memory(server.pid, "smaps_rollup", "Pss"))
            after = [snapshot(pid) for pid in pids]
            end = sample(server)
            peer.stdin.write("closed\n")
            peer.stdin.flush()
            if peer.wait(timeout=10) or peer.stdout.read() or server.poll() is not None:
                raise ValueError("unexpected process exit")
    ticks = [attribute(pid, a, b, ns) | {"cpu_ns": ns}
             for pid, a, b, ns in zip(pids, before, after, totals, strict=True)]
    n, wall, p50, p99, dials = reply.split(",")
    return dict(bytes=size, warm=WARM, requests=int(n), dials=int(dials), wall_ns=int(wall),
                p50_us=float(p50), p99_us=float(p99), pss_kib=pss, server=ticks[0], client=ticks[1],
                start=start, end=end)


def run(root, client, within, sizes):
    if not __debug__ or digest(client) != CLIENT:
        raise ValueError("enable assertions and use the pinned client")
    ids = pins(root)
    for size in sizes:
        row = measure(root, client, size)
        if pins(root) != ids or digest(client) != CLIENT or row["requests"] != COUNT:
            raise ValueError("changed binary or short reply count")
        print(json.dumps(dict(ids=ids, driver=CLIENT, **row), separators=(",", ":")), flush=True)
        if ("switch" in delta(row)) != within:
            raise ValueError("wrong observer")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("client", type=Path)
    parser.add_argument("--within", action="store_true")
    parser.add_argument("--size", type=int, choices=SIZES, help="check only one of the two stores")
    args = parser.parse_args()
    run(args.root.resolve(), args.client.resolve(), args.within, [args.size] if args.size else SIZES)
