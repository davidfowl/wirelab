"""Compare the existing store, immutable snapshots and the nginx reference."""
import argparse
from itertools import permutations
import json
import os
from pathlib import Path
import re
from statistics import median
import tempfile

from ...check import require, validate_batch, validate_timing
from ...run import NGINX, capture, digest

ENGINES = ("baseline", "snapshot", NGINX)
WORKLOADS = ("3 B", "64 KiB", "1 MiB", "100 open")


def orders(direct):
    if not direct:
        yield from permutations(ENGINES)
        return
    # Each server occupies each position twice. Within each block of
    # four rounds each ordered pair occurs once as adjacent servers.
    for servers in ((*ENGINES, "direct"), ("direct", "baseline", NGINX, "snapshot")):
        for start in range(4):
            yield tuple(servers[(start + i) % 4] for i in (0, 1, 3, 2))


def plan(direct):
    for trial, order in enumerate(orders(direct), 1):
        for case in WORKLOADS:
            for engine in order:
                yield trial, case, engine


def run(args):
    if any(k.startswith("CPUPROFILE") or k == "LD_PRELOAD" for k in os.environ):
        raise ValueError("disable profiling first")
    os.sched_setaffinity(0, {4})
    binaries = {"baseline": args.baseline, "snapshot": args.snapshot, NGINX: args.nginx}
    if args.direct:
        binaries["direct"] = args.direct
    print(json.dumps({k: digest(v) for k, v in dict(binaries, load=args.load).items()}), flush=True)
    for trial, case, engine in plan(bool(args.direct)):
        with tempfile.TemporaryDirectory() as folder:
            row = capture(NGINX if engine == NGINX else "Blood", binaries[engine].resolve(),
                          args.load.resolve(), case, Path(folder), None)
            print(json.dumps(dict(trial=trial, case=case, engine=engine, **row)), flush=True)


def validate(artifacts, rows):
    direct = "direct" in artifacts
    engines = (*ENGINES, "direct") if direct else ENGINES
    require(artifacts.keys() == {*engines, "load"} and len(set(artifacts.values())) == len(engines) + 1
            and all(re.fullmatch("[0-9a-f]{64}", v) for v in artifacts.values()), "artifacts")
    for row, key in zip(rows, plan(direct), strict=True):
        require((row["trial"], row["case"], row["engine"]) == key, key)
        validate_batch(row, key, row["case"])
        validate_timing(row, key, {"trial", "case", "engine", "requests", "dials"},
                        5 if row["engine"] == NGINX else 1)
    return engines


def report(path):
    artifacts, *rows = map(json.loads, path.read_text().splitlines())
    engines = validate(artifacts, rows)
    direct = "direct" in engines
    print("case engine CPU_us/GET runnable_wait_us/GET GET/s p50_us p99_us end_KiB total_redials")
    for case in WORKLOADS:
        groups = {}
        for engine in engines:
            group = [r for r in rows if r["engine"] == engine and r["case"] == case]
            groups[engine] = group
            costs = [median(r[k] / r["requests"] / 1000 for r in group) for k in ("cpu_ns", "wait_ns")]
            rate = median(r["requests"] * 1e9 / r["wall_ns"] for r in group)
            stats = [median(r[k] for r in group) for k in ("p50_us", "p99_us", "end_kib")]
            print(case, engine, *(round(x, 2) for x in costs), round(rate), *stats, sum(r["dials"] for r in group))
        candidate = "direct" if direct else "snapshot"
        for other in engines:
            if other == candidate:
                continue
            for field in ("cpu_ns", "p99_us", "wall_ns", "end_kib"):
                ratios = [a[field] / b[field] for a, b in zip(groups[candidate], groups[other], strict=True)]
                print(candidate + "/" + other, field, *(round(x, 3) for x in ratios),
                      "median", round(median(ratios), 3), "lower", sum(x < 1 for x in ratios))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path)
    parser.add_argument("--direct", type=Path)
    for name in ("baseline", "snapshot", "nginx", "load"):
        parser.add_argument("--" + name, type=Path)
    args = parser.parse_args()
    if args.report:
        report(args.report)
    elif not __debug__ or not all((args.baseline, args.snapshot, args.nginx, args.load)):
        parser.error("supply all four binaries and run without -O")
    else:
        run(args)
