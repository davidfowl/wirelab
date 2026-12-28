"""Observe the unchanged Blood example from the existing stamped client."""
from argparse import ArgumentParser
from collections import Counter
import gzip
import json
from pathlib import Path
from unittest.mock import patch

from tests.library import idle_slots
from tests.server.admission.receive_stamps import stamps
from . import cutoff, public, receipt_budget, vacancy_gate
from .. import split
from ..gates import require

PIN = vacancy_gate.REPLY


def capture(path, binary, reverse):
    with public.hosts(binary.resolve(), PIN) as apps, gzip.open(path, "xt") as out:
        for n in receipt_budget.order(reverse):
            row = dict(name=n, sha256=PIN)
            with patch.object(idle_slots, "busy", receipt_budget.stamped):
                try:
                    row.update(split.trial(apps[n], True, analyze=lambda trace: {"trace": trace}))
                except (OSError, ValueError, AssertionError, RuntimeError) as error:
                    row["failure"] = repr(error)
            print(json.dumps(row), file=out, flush=True)


def observations(trace):
    before, after = trace["before"], trace["after"]
    low, high = stamps.offsets(before, after)
    packets = dict(trace["packets"])

    def take(peer, attempts, checked):
        nonlocal low, high
        values = packets.pop(str(peer["port"]))
        for stamp, a, b in zip(values, attempts, checked, strict=True):
            require(before[2] <= a <= b <= after[0], "sample order")
            stamps.bounds(before, after, stamp, a, b)
            low, high = max(low, stamp - b), min(high, stamp - a)
            require(low <= high, "no common offset")
        return values

    waiter = trace["waiter"]
    (last,) = take(waiter, [waiter["connected"]], [waiter["received"]])
    owners = []
    for c in trace["clients"]:
        values = take(c, c["sends"], [c["replies"][0], *c["verified"]])
        owners.append(values[1:])
        for _, port in c.get("reconnected", []):
            require(packets.pop(str(port)) == [], "unexpected replacement reply")
    require(not packets, "extra socket")
    # Intersect across all 329 replies before evaluating any threshold.
    owners = [[(stamp - high, stamp - low) for stamp in values] for values in owners]
    return owners, (last - high, last - low)


def phase(at, attempt, lo, hi, checked):
    if attempt >= at:
        return "not attempted"
    if lo >= at:
        return "not received"
    if hi >= at:
        return "uncertain"
    return "verified" if checked < at else "received"


def analyze(row):
    paths, lost = cutoff.inspect(row)
    trace = row["trace"]
    start = trace["waiter"]["start"]
    counts, bounds = Counter(), []
    owners, _ = observations(trace)
    for c, times, path in zip(trace["clients"], owners, paths, strict=True):
        if lost is not None:
            counts[phase(start + cutoff.boundary(lost), c["sends"][lost],
                         *times[lost-1], c["verified"][lost-1])] += 1
        # Subtract only intervals on this client's path before its final attempt.
        bounds.append(tuple(path[-1] - sum(pair[k] - attempt for pair, attempt in
                                           zip(times[:-1], c["sends"][1:-1], strict=True))
                            for k in (1, 0)))
    return lost, counts, tuple(map(min, zip(*bounds, strict=True)))


def savings(trace, owners):
    # With zero handover cost, how much of each attempt-to-receipt
    # interval would have to disappear to make any path viable?
    results = []
    for c, pairs in zip(trace["clients"], owners, strict=True):
        attempt = c["sends"][-1] - trace["waiter"]["start"]
        total = sum(hi - sent for (_, hi), sent in zip(pairs[:-1], c["sends"][1:-1], strict=True))
        results.append((attempt, total))
    return results


def detail(row, lost):
    trace = row["trace"]
    owners, waiter = observations(trace)
    start = trace["waiter"]["start"]
    index = lost or 40
    at = start + cutoff.boundary(index)
    print("first final attempt and waiter receipt ns from start",
          min(c["sends"][-1] for c in trace["clients"]) - start, *(t - start for t in waiter))
    print("attempt and maximum removable ns", savings(trace, owners))
    for i, (c, times) in enumerate(zip(trace["clients"], owners, strict=True)):
        if c["sends"][index] < at:
            print("client", i, "attempt, send return, receipt bounds and verification ns from threshold",
                  *(t - at for t in (c["sends"][index], c["sent"][index-1],
                                     *times[index-1], c["verified"][index-1])))


def replay(path, reverse):
    failed = False
    with gzip.open(path, "rt") as stream:
        for line, n in zip(stream, receipt_budget.order(reverse), strict=True):
            row = json.loads(line)
            require("failure" not in row and (row["name"], row["sha256"]) == (n, PIN), "trial")
            costs = [row[k] for k in ("waiter_ms", "server_cpu_ms", "client_cpu_ms", "peak_kib")]
            require(min(costs) > 0 and idle_slots.LIMIT * 10**9 == cutoff.END, "cost or limit")
            lost, counts, estimates = analyze(row)
            print(n, *costs, lost, dict(counts), *estimates)
            if not row["passed"]:
                detail(row, lost)
                failed = True
    return int(failed)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--capture", type=Path)
    parser.add_argument("--reverse", action="store_true")
    args = parser.parse_args()
    if args.capture:
        capture(args.path, args.capture, args.reverse)
    raise SystemExit(replay(args.path, args.reverse))
