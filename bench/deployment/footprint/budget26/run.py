"""CPU, memory and latency of one ordinary server at a time. No forced collections."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import select
import subprocess
import time

from bench.library import memory, process_clock
from bench.scale.active.run import summarize
from ..run import PORT, child, line, ready, sample, check, store, port_lock, counters

MIB = 1 << 20
BUDGET = {"GCGen0MaxBudget": MIB}
REGION = {"GCRegionSize": MIB}
SETTINGS = {
    "jit": {}, "stock": {}, "repeat": {}, "projected": {},
    "combined": {}, "combined2": {"GCGen0MaxBudget": 2 * MIB},
    "combined3": {"GCGen0MaxBudget": 3 * MIB},
    "two": {"GCGen0MaxBudget": 2 * MIB},
    "young": BUDGET, "region": REGION, "both": BUDGET | REGION,
    "hard": {"GCHeapHardLimit": 16 * MIB},
}
SCREEN = ("jit", "stock", "projected", "region", "both", "young", "hard")
STAGES = ("probe", "screen", "confirm", "diagnostics", "follow", "combined-probe", "sampled", "three-probe")
CASES = {
    "screen": (1000, 40000),
    "burst": (1000, 96000),
    "four": (150000, 40000),
}


def variant(arm):
    if arm in ("combined", "combined2", "combined3"):
        return "combined"
    return "stock" if arm in ("stock", "repeat", "jit") else "projected"


def schedule(stage):
    if stage == "screen":
        for n, order in enumerate((SCREEN, SCREEN[::-1]), 1):
            for arm in order:
                yield n, "screen", arm, False
        return
    if stage == "probe":
        for arm in SCREEN[1:]:
            yield 1, "screen", arm, True
        return
    if stage == "three-probe":
        for case in ("burst", "four"):
            yield 1, case, "combined3", True
        return
    if stage in ("confirm", "follow", "sampled"):
        arms = ("stock", "projected", "two", "repeat") if stage == "confirm" else (
            "stock", "combined", "combined2", "repeat")
        if stage == "sampled":
            arms = ("stock", "combined2", "combined3", "repeat")
        for n in range(4):
            for case in (("burst", "four") if n % 2 == 0 else ("four", "burst")):
                for offset in (0, 1, -1, 2):
                    yield n + 1, case, arms[(n + offset) % len(arms)], False
        return
    if stage in ("diagnostics", "combined-probe"):
        names = ("stock", "projected", "two") if stage == "diagnostics" else ("combined", "combined2")
        for n, order in enumerate((names, names[::-1]), 1):
            for case in ("burst", "four"):
                for arm in order:
                    yield n, case, arm, True
        return
    raise ValueError(stage)


def config(proc):
    settings = {}
    # Use a single blocking stream after the first line. TextIO may prefetch
    # subsequent lines and leave the fd unreadable even with buffered data.
    item = line(proc)
    while item != "configured":
        key, value = item.split()
        settings[key] = int(value)
        item = proc.stdout.readline().strip()
    return settings


def pss(proc):
    return memory(proc.pid, "smaps_rollup", "Pss")


def request(root, proc, case, probe, sampled):
    warmup, timed = CASES[case]
    four = case == "four"
    args = ([root / "load", PORT, "/stored-body", 3, 1000, 4, warmup, timed] if four else
            [root / "active", PORT, 1000, timed // 1000])
    clock = process_clock(proc.pid)
    with child(list(map(str, args))) as client:
        if line(client) != "ready":
            raise ValueError("warmup")
        check(sample(proc.pid, PORT), 1000)
        warm = pss(proc)
        before = counters(proc, "sample") if probe else None
        samples = []
        start = clock()
        client.stdin.write("go\n")
        client.stdin.flush()
        if sampled:
            deadline = time.monotonic() + 60
            while not select.select([client.stdout], [], [], 0.05)[0]:
                if time.monotonic() > deadline:
                    raise TimeoutError("timed requests")
                samples.append(pss(proc))
        result = line(client)
        spent = clock() - start
        end = pss(proc)
        after = counters(proc, "sample") if probe else None
        check(sample(proc.pid, PORT), 1000)
        if four:
            n, wall, p50, p99, redials = result.split(",")
            if int(n) != timed or int(redials):
                raise ValueError("unexpected count or redial")
            latency = [float(p50), float(p99)]
            exchange = latency
        else:
            if result != "done":
                raise ValueError("wave")
            detail = summarize(json.loads(line(client)), 1000, timed // 1000)
            if detail["checked"] != timed:
                raise ValueError("incomplete waves")
            wall = detail["wall_ns"]
            latency = detail["release_us"][:2]
            exchange = detail["exchange_us"][:2]
        if four:
            client.stdin.write("x")
        client.stdin.close()
        if client.wait(timeout=10):
            raise RuntimeError("client failed")
    row = dict(warm=warm, end=end, warmup=warmup, checked=timed, cpuNs=spent, wallNs=int(wall),
               latency=latency, exchange=exchange, before=before, after=after)
    if sampled:
        row["samples"] = samples
    return row

def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def trial(root, batch, case, arm, probe, sampled):
    kind = "probe" if probe else "ordinary"
    directory = root / f"{variant(arm)}-{kind}"
    exe = root / "jit/Store" if arm == "jit" else directory / "app/Store"
    inputs = [exe, root / ("load" if case == "four" else "active")]
    if arm == "jit":
        inputs.extend(root / "jit" / name for name in ("Store.dll", "Http11.dll", "Store.runtimeconfig.json"))
    else:
        inputs.append(directory / "Http11.dll")
    hashes = {file.name: digest(file) for file in inputs}
    env = {**os.environ, **{"DOTNET_" + k: hex(v) for k, v in SETTINGS[arm].items()}}
    with port_lock(PORT), subprocess.Popen([exe, str(PORT), "1024"], stdin=subprocess.PIPE,
                                           stdout=subprocess.PIPE, env=env, text=True) as proc:
        try:
            ready(proc)
            settings = config(proc) if probe else None
            idle = pss(proc)
            store(PORT, bytes(range(3)))
            data = request(root, proc, case, probe, sampled)
            if proc.poll() is not None:
                raise RuntimeError("server exited")
        finally:
            proc.kill()
            proc.wait()
    return dict(batch=batch, case=case, arm=arm, probe=probe, hashes=hashes,
                config=settings, idle=idle, **data)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("stage", choices=STAGES)
    args = parser.parse_args()
    if (not __debug__ or os.sched_getaffinity(0) != set(range(4))
            or os.getenv("DOTNET_PROCESSOR_COUNT") != "4"
            or any(k.upper().startswith(("DOTNET_GC", "COMPLUS_", "MALLOC_", "LD_PRELOAD"))
                   for k in os.environ)):
        raise ValueError("use assertions, four processors and clean runtime settings")
    for job in schedule(args.stage):
        data = trial(args.root.resolve(), *job, sampled=args.stage == "sampled")
        print(json.dumps(data, separators=(",", ":")), flush=True)


if __name__ == "__main__":
    main()
