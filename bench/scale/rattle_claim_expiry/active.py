"""Same pinned, checked active workload with post-#367 stock and two adapters."""
import argparse
import json
import os
from pathlib import Path

from bench.scale.rattle_watches import trial
from bench.scale.rattle_watches.pairs import ratios
from .pins import PINS, require, verify

ORDER = ("stock", "guard4", "Hyper", "control8", "control4", "guard8")


def adapter(arm):
    if arm in ("stock", "Hyper"):
        return arm, arm
    return arm[:-1], {"4": "four", "8": "eight"}[arm[-1]]


def schedule(reverse=False):
    if reverse:
        yield from reversed(list(schedule()))
        return
    for i in range(6):
        for size in ((1000, 100) if i % 2 else (100, 1000)):
            for arm in ORDER[i:] + ORDER[:i]:
                yield i+1, size, arm


def capture(path, folder, driver, hyper, reverse):
    require(__debug__ and os.sched_getaffinity(0) == {0, 1, 2, 3}, "CPUs 0-3")
    require(os.getenv("GOMAXPROCS") == os.getenv("TOKIO_WORKER_THREADS") == "4", "runtime size")
    require("WIRELAB_CLAIM_MS" not in os.environ, "trace must be off")
    bins = {arm: folder/arm for arm in ("stock", "control", "guard")}
    bins.update(active=driver, Hyper=hyper)
    verify(bins)
    with path.open("x") as stream:
        for n, size, arm in schedule(reverse):
            name, width = adapter(arm)
            data = trial.trial(bins, width, size, variant=name)
            row = dict(round=n, clients=size, arm=arm, sha256=PINS[name], driver=PINS["active"], **data)
            print(json.dumps(row), file=stream, flush=True)
    verify(bins)


def read(lines, reverse):
    groups = {(n, arm): [] for n in (100, 1000) for arm in ORDER}
    for line, (n, size, arm) in zip(lines, schedule(reverse), strict=True):
        data = json.loads(line)
        name, width = adapter(arm)
        require((data["round"], data["clients"], data["arm"]) == (n, size, arm), "order")
        require(data["sha256"] == PINS[name] and data["driver"] == PINS["active"], "binary")
        row = dict(round=n, clients=size, server="Hyper" if arm == "Hyper" else "Rattle", **data["result"])
        trial.report.check(row)
        regs = data["registrations"]
        if arm == "Hyper":
            require(regs == [], "unexpected readings")
        elif row["status"] == "ok":
            count = trial.WATCHES[width]
            require(len(regs) == count and regs == sorted(regs), "rooms")
            require(all(type(x) is int and 0 <= x <= trial.pool(size)["connections"]//count for x in regs),
                    "capacity")
        groups[size, arm].append(row)
    return groups


def compare(groups, reverse=None):
    for size in (100, 1000):
        for arm in ("guard4", "guard8"):
            for control in ("stock", "control"+arm[-1], "Hyper"):
                wins, *values = ratios(groups, size, arm, control, reverse=reverse)
                print(size, arm, control, wins, *(round(v, 4) for v in values))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--capture", type=Path, nargs=3)
    options = parser.add_mutually_exclusive_group()
    options.add_argument("--reverse", action="store_true")
    options.add_argument("--combine", type=Path)
    args = parser.parse_args()
    if args.capture:
        capture(args.path, *(p.resolve() for p in args.capture), args.reverse)
    with args.path.open() as stream:
        groups = read(stream, args.reverse)
    if trial.summarize(groups):
        raise SystemExit(1)
    if args.combine:
        with args.combine.open() as stream:
            other = read(stream, True)
        if trial.summarize(other):
            raise SystemExit(1)
        compare(groups, other)
    else:
        compare(groups)
