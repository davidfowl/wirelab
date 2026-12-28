"""Locate the time spent on each side of a split GET in the guarded example."""
from argparse import ArgumentParser
from collections import defaultdict
from functools import partial
import gzip
import json
from pathlib import Path
from statistics import median
import subprocess
from tempfile import TemporaryFile
from unittest.mock import patch

from .. import dispatch, split
from ..gates import require
from . import public

MARKED = "109264902a50f26736af15bbfeefbfcffd0d280546219148c06f4b97d4a7dc0a"
PINS = dict(plain=public.PIN, marked=MARKED)
PLAN = [(str(n), arm) for n in (1, 2, 4) for arm in PINS]


def order(reverse):
    return PLAN[::-1] if reverse else PLAN


def capture(file, binaries, reverse):
    with public.hosts(binaries[0].resolve(), PINS["plain"]) as plain, public.hosts(binaries[1].resolve(), MARKED) as marked, \
            gzip.open(file, "xt") as out:
        for watches, arm in order(reverse):
            app = dict(plain=plain, marked=marked)[arm][watches]
            row = dict(name=watches, arm=arm, sha256=PINS[arm])
            with TemporaryFile() as log, patch.object(split, "listener", partial(split.listener, output=log)):
                try:
                    row.update(split.trial(app, True, analyze=lambda trace: {"trace": trace}))
                except (OSError, ValueError, AssertionError, RuntimeError) as error:
                    row["failure"] = repr(error)
                log.seek(0)
                row["marks"] = log.read().decode().splitlines()
            print(json.dumps(row), file=out, flush=True)
            print(watches, arm, row.get("waiter_ms"), len(row["marks"]), row.get("failure"), flush=True)


def correlate(row):
    """Match the eight serialized initial GETs by time, then by accept stamp."""
    trace = row["trace"]
    split.progress(trace)
    groups = defaultdict(dict)
    seats = {}
    for line in row["marks"]:
        accepted, slot, i, count, called, start, head, write, done = map(int, line.split())
        require(0 < accepted <= start <= head <= write <= done and (called == 0 or accepted <= called <= start), "server clock")
        require(0 <= slot < 8 // int(row["name"]) and count == 1 and 0 <= i <= 40,
                "place or multiple requests in one visit")
        require(seats.setdefault(accepted, slot) == slot and i not in groups[accepted], "identity")
        groups[accepted][i] = (called, start, head, write, done)
    require(len(groups) == 9, "ambiguous accepts")
    waiter = trace["waiter"]
    results = []
    for peer in trace["clients"]:
        sent, reply = peer["sends"][0], peer["replies"][0]
        keys = [a for a, visits in groups.items() if 0 in visits and
                sent <= visits[0][2] <= visits[0][3] <= reply]
        require(len(keys) == 1, "initial match")
        visits = groups.pop(keys[0])
        require(set(visits) == set(range(41)), "sequence")
        intervals = []
        for i in range(1, 41):
            called, start, head, write, done = visits[i]
            attempt, verified = peer["sends"][i], peer["verified"][i-1]
            require(attempt <= called <= start <= head <= write <= verified, "unmatched call")
            # Verification can precede the sending thread's next clock read.
            # The final two metrics overlap the first five. Never add them.
            intervals.append((called-attempt, start-called, head-start, write-head,
                              verified-write, done-write, int(done > verified)))
        results.append((peer["sends"][-1]-waiter["start"], intervals))
    (accepted, visits), = groups.items()
    require(set(visits) == {0} and waiter["start"] <= accepted <= visits[0][2]
            <= visits[0][3] <= waiter["received"], "waiter match")
    return results


def budgets(results, trace):
    evidence = []
    totals = []
    for (elapsed, spans), peer in zip(results, trace["clients"], strict=True):
        # Only the first 39 exchanges precede the final attempt.
        phases = tuple(map(sum, zip(*spans[:-1], strict=True)))
        totals.append((elapsed, elapsed-phases[3], elapsed-sum(phases[1:4]),
                       elapsed-sum(phases[:5])))
        lead = trace["waiter"]["start"] - peer["sends"][1]
        sleeps = sum(b-a for a, b in peer["sleep"][:-1])
        outside = sum(a-v for a, v in zip(peer["sends"][2:], peer["verified"][:-1], strict=True)) - sleeps
        evidence.append(",".join(map(str, (elapsed, lead, sleeps, outside, *phases[:5], *totals[-1][1:]))))
    subprocess.run(["lean", "-DwarningAsError=true", "--run", Path(__file__).with_name("Service.lean"),
                    *evidence], check=True)
    return tuple(map(min, zip(*totals, strict=True)))


def replay(file, reverse):
    require(split.idle_slots.LIMIT * 1e9 == dispatch.LIMIT, "changed deadline")
    failed = False
    with gzip.open(file, "rt") as stream:
        for line, (n, arm) in zip(stream, order(reverse), strict=True):
            row = json.loads(line)
            require("failure" not in row and (row["name"], row["arm"], row["sha256"])
                    == (n, arm, PINS[arm]), "missing trial or pin")
            require(min(row[k] for k in ("client_cpu_ms", "server_cpu_ms", "peak_kib")) > 0, "cost")
            path = dispatch.path(row["trace"])
            require(path["elapsed"] == round(row["waiter_ms"] * split.MS) and
                    row["passed"] is (path["elapsed"] < dispatch.LIMIT), "deadline")
            failed |= not row["passed"]
            print(n, arm, *(round(row[k], 3) for k in ("waiter_ms", "server_cpu_ms", "client_cpu_ms", "peak_kib")))
            if arm == "plain":
                require(row["marks"] == [], "unexpected control marks")
                continue
            results = correlate(row)
            sums = budgets(results, row["trace"])
            require(sums[0] == path["elapsed"] - path["tail"] and sums[-1] >= path["floor"],
                    "attempt partition")
            print("earliest ms", *(round(x / split.MS, 3) for x in sums))
            samples = [sample for _, spans in results for sample in spans]
            *phases, overlaps = zip(*samples, strict=True)
            first = min(results, key=lambda item: item[0])[1][:-1]
            print("after send path ms", round(sum(max(x[4]-x[5], 0) for x in first) / split.MS, 3))
            print("first ms", *(round(sum(p) / split.MS, 3)
                                 for p in list(zip(*first, strict=True))[:6]))
            print("median us", *(round(median(p) / 1000, 2) for p in phases), "overlap", sum(overlaps))
            print("p99 us", *(round(sorted(p)[(99 * len(p) - 1) // 100] / 1000, 2) for p in phases))
    return int(failed)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    parser.add_argument("--capture", nargs=2, type=Path, metavar=("PLAIN", "MARKED"))
    parser.add_argument("--reverse", action="store_true")
    args = parser.parse_args()
    if args.capture:
        capture(args.file, args.capture, args.reverse)
    raise SystemExit(replay(args.file, args.reverse))
