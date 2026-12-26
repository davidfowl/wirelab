"""Compare reuse and admission over two opposite launch orders. Keep misses."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
from tempfile import TemporaryFile

from ...clock.replay import require
from ..run import launch

WAIT = {"current": 100, "gap": 400, "window": 700}
BUILDS = ("runtime", "plain")


def cases(group):
    if group == "trace":
        for case, delays in (("waiter", (0, 200, 350)), ("reuse", (350, 400, 550))):
            for delay in delays:
                for policy in WAIT:
                    yield case, delay, "shared", "runtime", policy
    elif group == "silent":
        for case, delay in (("waiter", 0), ("reuse", 350), ("reuse", 400), ("fixed", 0)):
            for load in ("shared", "competing"):
                for policy in WAIT:
                    yield case, delay, load, "runtime", policy
                yield case, delay, load, "plain", "gap"
    else:
        require(group == "controls", "unknown workload")
        for case in ("crowded", "paired", "busy", "split", "full", "idle", "silent", "started"):
            yield case, 0, "shared", "plain", "gap"
            if case in ("busy", "split"):
                yield case, 0, "apart", "plain", "gap"
            if case == "crowded":
                yield case, 0, "competing", "plain", "gap"


def schedule(group):
    points = list(cases(group))
    for block, order in enumerate((points, reversed(points))):
        for point in order:
            yield block, *point


def execute(apps, cpus, point, trace):
    block, case, delay, load, build, policy = point
    args = (str(WAIT[policy]), str(int(trace))) if build == "runtime" else ()
    with TemporaryFile(mode="w+") as output:
        row = launch(apps[build], (block, case, load, "plain", policy), cpus,
                     arguments=args, output=output,
                     move_delay_ms=delay if case == "waiter" else 0,
                     reuse_ns=delay * 1_000_000 if case == "reuse" else None)
        output.seek(0)
        lines = output.read().splitlines()
    if args:
        require(lines and lines.pop(0) == "policy " + " ".join(args), "wrong native mode")
    if trace:
        row["events"] = [list(map(int, line.split())) for line in lines]
    else:
        require(not lines, "unexpected logging during timing")
    return dict(build=build, delay_ms=delay, **row)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("group", choices=("trace", "silent", "controls"))
    args = parser.parse_args()
    cpus = sorted(os.sched_getaffinity(0))[:2]
    require(__debug__ and len(cpus) == 2, "need assertions and two CPUs")
    os.sched_setaffinity(0, {cpus[0]})
    apps = {key: args.work.resolve() / "gap" / key / "examples/blood/probe" for key in BUILDS}
    hashes = {key: sha256(file.read_bytes()).hexdigest() for key, file in apps.items()}
    print(json.dumps(dict(group=args.group, cpus=cpus, hashes=hashes)), flush=True)
    failed = False
    for point in schedule(args.group):
        row = execute(apps, cpus, point, args.group == "trace")
        print(json.dumps(row, separators=(",", ":")), flush=True)
        failed |= not row["passed"]
    raise SystemExit(int(failed))


if __name__ == "__main__":
    main()
