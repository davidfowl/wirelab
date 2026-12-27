"""One local .NET 11 store per sample, with separate ordinary and GC runs."""
import argparse
from contextlib import contextmanager, nullcontext
import hashlib
import json
import os
from pathlib import Path
import select
import socket
import subprocess
import tempfile
import time

from bench.library import memory, process_clock
from bench.scale.run import SPARE, store
from bench.deployment.smallest.run import CASES
from bench.deployment.heap.sustained.parked.live.drain.sockets import check, sample
from tests.interop import port_lock
from .memory import snapshot, split

PORT = 28739
ARMS = ("jit-stock", "aot-stock", "jit-probe", "aot-probe")


def schedule(pilot=False):
    pairs = [(arm, peers, (peers or 1000) + SPARE) for peers in (0, 4, 1000) for arm in ARMS]
    if not pilot:
        pairs.extend((arm, 4, 1024) for arm in ARMS)
    for batch, order in enumerate((pairs, reversed(pairs)), 1):
        for arm, peers, slots in order:
            yield batch, arm, peers, slots
    if not pilot:
        yield 3, "jit-held-probe", 1000, 1024


def line(proc):
    if not select.select([proc.stdout], [], [], 60)[0]:
        raise TimeoutError("no response at barrier")
    return proc.stdout.readline().strip()


@contextmanager
def child(command):
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as proc:
        try:
            yield proc
        finally:
            if proc.poll() is None:
                proc.kill()
            proc.wait()


def ready(proc):
    for _ in range(150):
        if proc.poll() is not None:
            raise RuntimeError("listener exited")
        try:
            with socket.create_connection(("127.0.0.1", PORT), timeout=1):
                break
        except ConnectionRefusedError:
            time.sleep(.1)
    else:
        raise TimeoutError("startup")
    time.sleep(.1)
    # The dial above can still be closing at the original 100 ms sample.
    start = time.monotonic()
    first = current = sample(proc.pid, PORT)
    while current != dict(listening=1, established=0, other=0, duplicates=0):
        if time.monotonic() - start >= 2:
            raise TimeoutError("readiness connection still present")
        time.sleep(.025)
        current = sample(proc.pid, PORT)
    check(current, 0)
    return first


@contextmanager
def traffic(root, server, peers):
    size, count, warmup, timed = CASES[f"{peers} open"]
    store(PORT, bytes(range(size)))
    clock = process_clock(server.pid)
    with child([root / "load", *map(str, (PORT, "/stored-body", size, count, 4, warmup, timed))]) as client:
        if line(client) != "ready":
            raise ValueError("warmup")
        start = clock()
        client.stdin.write("go\n")
        client.stdin.flush()
        fields = line(client).split(",")
        cpu = clock() - start
        n, wall, p50, p99, dials = fields
        if int(n) != timed:
            raise ValueError("GET count")
        yield dict(warmup=warmup, checked=int(n), cpuNs=cpu, wallNs=int(wall),
                   p50us=float(p50), p99us=float(p99), redials=int(dials))
        client.stdin.write("x")
        client.stdin.close()
        if client.wait(timeout=10):
            raise RuntimeError("client failed")


def counters(proc, command):
    proc.stdin.write(command + "\n")
    proc.stdin.flush()
    allocated, used, committed, g0, g1, g2, cpus, server = line(proc).split()
    if server != "True" or int(cpus) != 4:
        raise ValueError("expected server GC and four processors")
    return dict(allocated=int(allocated), used=int(used), lastCommitted=int(committed),
                collections=list(map(int, [g0, g1, g2])))


def inspect(root, proc, ranges):
    # No dump, mapping names, thread identifiers or addresses in the archive.
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        dump = Path(tmp) / "private.dmp"
        result = subprocess.check_output(["dotnet", root / "reader/Reader.dll", str(proc.pid), dump],
                                         text=True, input=json.dumps(ranges), timeout=60)
        return json.loads(result)


def measure(root, batch, arm, peers, slots):
    jit = arm.startswith("jit-")
    probe = arm.endswith("-probe")
    exe = root / arm / ("Store.dll" if jit else "Store")
    binaries = [exe, exe.with_name("Http11.dll"), exe.with_suffix(".runtimeconfig.json")] if jit else [exe]
    digest = hashlib.sha256(b"".join(path.read_bytes() for path in binaries)).hexdigest()
    command = (["dotnet"] if jit else []) + [exe, str(PORT), str(slots)]
    with port_lock(PORT), child(command) as proc:
        first = ready(proc)
        row = dict(first=first, batch=batch, arm=arm, peers=peers, slots=slots, build=digest)
        with traffic(root, proc, peers) if peers else nullcontext() as timing:
            row["load"] = timing
            row["pss"] = memory(proc.pid, "smaps_rollup", "Pss")
            row["before"] = sample(proc.pid, PORT)
            check(row["before"], peers)
            if probe:
                row["natural"] = counters(proc, "sample")
                row["collected"] = counters(proc, "collect")
            row["rollup"] = memory(proc.pid, "smaps_rollup", "Pss")
            ranges, pages = snapshot(proc.pid)
            row["sum"] = sum(amount for _, amount in pages)
            stats = inspect(root, proc, ranges) if jit else None
            row.update(split(ranges, pages, stats))
            row["after"] = sample(proc.pid, PORT)
            check(row["after"], peers)
    return row


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    args = parser.parse_args()
    if not __debug__ or len(os.sched_getaffinity(0)) != 4 or os.getenv("DOTNET_PROCESSOR_COUNT") != "4":
        raise ValueError("use assertions and four CPUs")
    if any(key.upper().startswith(("DOTNET_GC", "COMPLUS_GC")) for key in os.environ):
        raise ValueError("unset collector overrides")
    os.umask(0o077)
    root = args.work.resolve()
    with (root / "trials.jsonl").open("x") as out:
        for case in schedule():
            print(*case, flush=True)
            print(json.dumps(measure(root, *case), separators=(",", ":")), file=out, flush=True)
