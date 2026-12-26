"""Run identical code with different idle thresholds and retain each launch."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
from tempfile import TemporaryFile

from ...clock.replay import require
from ..run import launch

# Each arm starts a fresh process. A and B are identical executable and
# arguments. S and T are the original separately compiled programs.
ARMS = {"A": ("runtime", "current"), "B": ("runtime", "current"),
        "W": ("runtime", "window"), "S": ("current/plain", "current"),
        "T": ("window/plain", "window")}
WAIT = {"current": 100, "window": 700}


def schedule(group):
    if group == "reverse":
        # Repeat the same fifty points in the opposite chronological order.
        yield from reversed(list(schedule("timed")))
    elif group == "timed":
        # Every arm occupies each position once within each load.
        for block in range(5):
            order = "AWSTB"[block:] + "AWSTB"[:block]
            for load in (("shared", "competing") if block % 2 == 0 else ("competing", "shared")):
                for arm in order if load == "shared" else reversed(order):
                    yield block, "fixed", load, arm
    else:
        cases = (("waiter", "shared"), ("reuse", "shared"), ("spare", "shared"),
                 ("fixed", "shared"), ("fixed", "competing"))
        for block in range(2):
            for case, load in cases if block == 0 else reversed(cases):
                for arm in "AW" if block == 0 else "WA":
                    yield block, case, load, arm


def execute(apps, cpus, point, trace):
    block, case, load, arm = point
    key, policy = ARMS[arm]
    args = (str(WAIT[policy]), str(int(trace))) if key == "runtime" else ()
    with TemporaryFile(mode="w+") as output:
        row = launch(apps[key], (block, case, load, "plain", policy), cpus,
                     arguments=args, output=output)
        output.seek(0)
        lines = output.read().splitlines()
    if args:
        require(lines and lines.pop(0) == "policy " + " ".join(args), "wrong native mode")
    if trace:
        row["events"] = [list(map(int, line.split())) for line in lines]
    else:
        require(not lines, "unexpected logging during timing")
    return dict(arm=arm, **row)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("group", choices=("trace", "timed", "reverse"))
    args = parser.parse_args()
    require(__debug__, "enable assertions")
    cpus = sorted(os.sched_getaffinity(0))[:2]
    os.sched_setaffinity(0, {cpus[0]})
    apps = {key: args.work.resolve() / key / "examples/blood/probe" for key, _ in ARMS.values()}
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
