"""Fresh native processes. Only collect GC counters on separate runs."""
import argparse
import hashlib
from itertools import permutations
import json
import os
from pathlib import Path
import time

from bench.deployment.footprint.board.check import replacement
from bench.deployment.footprint.run import PORT, child, counters, line, port_lock, ready, sample, check
from bench.library import memory, process_clock
from examples.apps.check import board, jobs

CASES = {
    "put": {"PUT": 3600},
    "one": {"PUT": 1800, "GET": 1800},
    "two": {"PUT": 1200, "GET": 2400},
    "eight": {"PUT": 400, "GET": 3200},
    "tiny": {"PUT": 400, "GET": 3200},
    "mixed": {"PUT": 400, "GET": 2000, "HEAD": 800, "304": 400},
}


def schedule():
    for batch, arms in enumerate(permutations(("stock", "candidate", "repeat")), 1):
        for name in CASES if batch % 2 else reversed(CASES):
            for lang in (("csharp", "rattle") if batch % 2 else ("rattle", "csharp")):
                for arm in arms:
                    yield batch, name, lang, arm
    for batch in (1, 2):
        for name in CASES if batch == 1 else reversed(CASES):
            yield batch, name, "blood", "stock"
            for arm in (("stock", "candidate") if batch == 1 else ("candidate", "stock")):
                yield batch, name, "probe", arm


def repeat_schedule():
    return [t for t in reversed(list(schedule())) if t[1] == "eight" and t[2] in ("csharp", "rattle")]


def command(root, lang, arm):
    candidate = arm == "candidate"
    if lang == "blood":
        return [root / "blood/full/apps", str(PORT)]
    if lang == "rattle":
        return [root / "rattle" / ("prepared" if candidate else "stock"), str(PORT)]
    variant = "cached" if candidate else "stock"
    mode = "probe" if lang == "probe" else "ordinary"
    return [root / f"csharp/{variant}-{mode}/app/Apps", str(PORT), "16"]


def preflight(root):
    commands = {tuple(command(root, lang, arm)) for _, _, lang, arm in schedule()}
    for cmd in sorted(commands):
        with port_lock(PORT), child(cmd) as proc:
            ready(proc)
            board(PORT)
            replacement(PORT)
            jobs(PORT)
            if proc.poll() is not None:
                raise RuntimeError("server exited during checks")


def pages(proc):
    return [memory(proc.pid, "smaps_rollup", key) for key in ("Rss", "Pss")]


def signal(proc, word):
    proc.stdin.write(word + "\n")
    proc.stdin.flush()


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def measure(root, batch, name, lang, arm):
    cmd = command(root, lang, arm)
    client = root / "client"
    row = dict(batch=batch, case=name, lang=lang, arm=arm, build=digest(cmd[0]), client=digest(client))
    with port_lock(PORT), child(cmd) as proc:
        ready(proc)
        clock = process_clock(proc.pid)
        with child(["taskset", "-c", "4", client, str(PORT), name]) as peer:
            if line(peer) != "ready":
                raise ValueError("warmup")
            if lang == "probe":
                row["warm"] = counters(proc, "sample")
            start = clock()
            signal(peer, "go")
            if line(peer) != "done":
                raise ValueError("measurement")
            elapsed = clock() - start
            if lang == "probe":
                row["held"] = counters(proc, "sample")
            else:
                row.update(cpuNs=elapsed, held=pages(proc))
            check(sample(proc.pid, PORT), 1)
            signal(peer, "check")
            stats = json.loads(line(peer))
            if peer.wait(timeout=10) or stats["Counts"] != CASES[name]:
                raise ValueError("request counts")
            row["counts"] = stats.pop("Counts")
            if lang != "probe":
                row.update(stats)
        time.sleep(.05)
        check(sample(proc.pid, PORT), 0)
        if lang == "probe":
            row["collected"] = counters(proc, "collect")
        else:
            row["drained"] = pages(proc)
    return row


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--repeat-eight", action="store_true")
    args = parser.parse_args()
    if not __debug__ or os.sched_getaffinity(0) != set(range(4)) or os.getenv("DOTNET_PROCESSOR_COUNT") != "4":
        raise ValueError("enable assertions, use CPUs 0-3 and four .NET processors")
    if any(key.upper().startswith(("DOTNET_GC", "COMPLUS_GC")) for key in os.environ):
        raise ValueError("unset collector overrides")
    preflight(args.root)
    for trial in repeat_schedule() if args.repeat_eight else schedule():
        if args.check and (trial[0] != 1 or trial[1] != "mixed" or trial[3] == "repeat"):
            continue
        print(json.dumps(measure(args.root, *trial), separators=(",", ":")), flush=True)
