"""Capture only aggregates from fresh Linux JIT stores. Dump once, after the last sample."""
import argparse
from collections import Counter
from contextlib import ExitStack
from hashlib import sha256
import json
import os
from pathlib import Path
import select
import subprocess
import tempfile
import time

from bench.library import memory
from ..memory import bounds
from ..run import PORT, ready, traffic, sample, check, port_lock
from .maps import snapshot

PINS = ("77a253cb", "90329ad4")
ARMS = {
    "stock": ("sample",),
    "observer": ("sample", "sample"),
    "collect": ("sample", "sample", "collect"),
    "gcFirst": ("sample", "sample", "collect", "trim"),
    "trimFirst": ("sample", "sample", "trim", "collect"),
    "oneArena": ("sample", "sample", "collect", "trim"),
}


SETTLE = ("sample", "after1s", "after5s", "trim")
EXPERIMENTS = {
    "base": tuple(ARMS),
    "settle": ("tierDefault", "tierOff"),
    "slabs": ("slabDefault", "slabOff"),
}
ARMS.update(tierDefault=SETTLE, tierOff=SETTLE,
            slabDefault=ARMS["trimFirst"], slabOff=ARMS["trimFirst"])


def schedule(experiment):
    order = [(pin, arm) for arm in EXPERIMENTS[experiment] for pin in PINS]
    for group, jobs in enumerate((order, reversed(order))):
        for pin, arm in jobs:
            yield group, pin, arm


def attribute(ranges, pages, info):
    # Lower bounds on known ranges. Include any remaining shared or ambiguous
    # space in other, even when a GC segment spans part of the same mapping.
    counts = Counter()
    for kind, kib in pages:
        counts[kind] += kib
    seen = set()
    uncertainty = 0
    for part in info["overlaps"]:
        i = part["i"]
        if i in seen or not 0 <= i < len(ranges):
            raise ValueError("duplicate or invalid mapping")
        seen.add(i)
        kind, kib = pages[i]
        size = ranges[i][1] - ranges[i][0]
        if part["threads"]:
            if part["gcUnion"] or kind != "other":
                raise ValueError("ambiguous stack")
            counts["stack"] += kib
            counts[kind] -= kib
        elif part["gcUnion"]:
            if kind != "other":
                raise ValueError("ambiguous GC range")
            low, high = bounds(size, kib, part["gcUnion"])
            lengths = [part[k] for k in ("gc", "gcFree", "gcBook", "handles")]
            if sum(lengths) != part["gcUnion"]:
                raise ValueError("overlapping GC ranges")
            gc, free, book, handles = (bounds(size, kib, length)[0] for length in lengths)
            shared = low - gc - free - book - handles
            if shared < 0:
                raise ValueError("overlapping GC categories")
            counts.update(gc=gc, free=free, metadata=book + handles, gcMixed=shared)
            counts[kind] -= low
            uncertainty += high - low
    if sum(counts.values()) != sum(v for _, v in pages) or min(counts.values()) < 0:
        raise ValueError("failed to balance mapping totals")
    return dict(parts=counts, uncertain=uncertainty, threads=info["threads"],
                serverGC=info["serverGC"], heaps=info["heaps"], buffers=info["buffers"])


def observe(write, read, action):
    write.write((action + "\n").encode())
    if not select.select([read], [], [], 15)[0]:
        raise TimeoutError("probe")
    reply = json.loads(read.readline())
    if reply["action"] != action or reply["serverGC"] != 1 or reply["processors"] != 4:
        raise ValueError("unexpected probe response")
    return reply


def measure(root, pin, arm):
    app = root / pin / "app"
    hook = root / "hook/NativeHook.dll"
    reader = root / "read/Reader.dll"
    files = [app / n for n in ("Store.dll", "Store.runtimeconfig.json", "Http11.dll")]
    files += [root / "load", reader, hook]
    hashes = {p.name: sha256(p.read_bytes()).hexdigest() for p in files}
    with port_lock(PORT), tempfile.TemporaryDirectory(dir=root) as tmp, ExitStack() as stack:
        env = dict(os.environ, DOTNET_PROCESSOR_COUNT="4", DOTNET_gcServer="1")
        if arm == "slabOff":
            env["DOTNET_JitHostMaxSlabCache"] = "0"
        if arm == "tierOff":
            env["DOTNET_TieredCompilation"] = "0"
        if arm == "oneArena":
            env["MALLOC_ARENA_MAX"] = "1"
        if arm != "stock":
            env.update(DOTNET_STARTUP_HOOKS=str(hook), WIRELAB_MEMORY_PIPES=tmp)
            pipes = []
            for name in ("in", "out"):
                path = Path(tmp) / name
                os.mkfifo(path)
                pipes.append(stack.enter_context(path.open("r+b", buffering=0)))
        cmd = ["dotnet", app / "Store.dll", str(PORT), "1024"]
        proc = stack.enter_context(subprocess.Popen(cmd, env=env, stdout=subprocess.DEVNULL))
        stack.callback(proc.kill)
        ready(proc)
        if arm != "stock":
            for _ in range(2):
                observe(*pipes, "sample")
        idle = memory(proc.pid, "smaps_rollup", "Pss")
        readings = []
        with traffic(root, proc, 1000) as load:
            start = time.monotonic()
            for action in ARMS[arm]:
                command = action
                if action in ("after1s", "after5s"):
                    delay = 1 if action == "after1s" else 5
                    time.sleep(max(0, start + delay - time.monotonic()))
                    command = "sample"
                counters = observe(*pipes, command) if arm != "stock" else None
                check(sample(proc.pid, PORT), 1000)
                pss = memory(proc.pid, "smaps_rollup", "Pss")
                ranges, pages, sizes = snapshot(proc.pid)
                parts = Counter()
                for k, amount in pages:
                    parts[k] += amount
                readings.append(dict(action=action, pss=pss, groups=parts, **sizes, counters=counters))
            # Starting another .NET process earlier would change the share of mapped files.
            result = subprocess.check_output(["dotnet", reader, str(proc.pid), Path(tmp) / "private.dmp"],
                                             input=json.dumps(ranges), text=True, timeout=90)
            detail = attribute(ranges, pages, json.loads(result))
            check(sample(proc.pid, PORT), 1000)
    return dict(idle=idle, readings=readings, load=load, hashes=hashes, **detail)


def capture(root, experiment):
    if not __debug__ or os.sched_getaffinity(0) != set(range(4)):
        raise ValueError("enable assertions and use CPUs 0-3")
    if any(k.lower().startswith(("complus_", "dotnet_gc", "dotnet_jit", "dotnet_tiered", "dotnet_startup_hooks", "malloc_",
                                "glibc_tunables", "ld_preload")) for k in os.environ):
        raise ValueError("remove allocator and runtime overrides")
    os.umask(0o077)
    for group, pin, arm in schedule(experiment):
        row = measure(root, pin, arm)
        print(json.dumps(dict(group=group, pin=pin, arm=arm, **row), separators=(",", ":")), flush=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root", type=Path)
    cli.add_argument("experiment", choices=EXPERIMENTS)
    args = cli.parse_args()
    capture(args.root.resolve(), args.experiment)
