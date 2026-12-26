"""Check sleeping reader order and preserve both shipping comparisons."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re
from statistics import median

from ... import replay as followers
from ....measure import compare, process_totals, verify_decisions
from ..replay import verify
from .capture import MODES, ORDER


def bracket(receive, stamps):
    entered, before, after, number = stamps
    if number != 45:
        raise ValueError("missing recvfrom observation")
    if not all(type(n) is int for n in stamps) or not receive <= entered <= before <= after <= 0:
        raise ValueError("reader sleep must precede listener launch")
    return -after


def split(data):
    groups = {mode: [] for mode in MODES}
    order = [(i, arm, mask, mode, queued) for i, (arm, mask) in enumerate(ORDER)
             for mode in (MODES if i % 2 == 0 else MODES[::-1]) for queued in (1, 128)]
    hashes = {}
    previous = [0] * 4
    for row, expected in zip(data, order, strict=True):
        if tuple(row[k] for k in ("run", "arm", "reader", "mode", "queued")) != expected:
            raise ValueError("interleaved order")
        app, library = row["hashes"]
        if (not all(re.fullmatch("[a-f0-9]{64}", h) for h in (app, library))
                or hashes.setdefault(row["arm"], (app, library)) != (app, library)):
            raise ValueError("changed listener build")
        if ("wait" in row) != (row["mode"] == "waiting"):
            raise ValueError("unexpected wait observations")
        # One reader thread drives the entire interleaved capture.
        current = row["readerClock"][0][0][2:]
        if any(a > b for a, b in zip(previous, current, strict=True)):
            raise ValueError("reader counter reversed between processes")
        previous = row["readerClock"][-1][1][2:]
        groups[row["mode"]].append(row)
    if len({library for _, library in hashes.values()}) != 2:
        raise ValueError("expected two library builds")
    return groups


def audit(mode, rows):
    verify(rows, thread=True)
    groups = list(followers.samples(rows, ORDER))
    leads = []
    for row, times in groups:
        if mode == "waiting":
            leads.extend(bracket(t["receive"], stamps)
                         for t, stamps in zip(times, row["wait"], strict=True))
    if leads:
        print("Sleep observation to launch, median µs", round(median(leads) / 1000, 1))
    totals = {}
    for queued, _, key, counts in (*compare(groups), *process_totals(groups, "first")):
        totals.setdefault((queued, key), Counter()).update(counts)
    verify_decisions(groups, totals)
    for (queued, key), counts in totals.items():
        if sum(counts.values()) != 12:
            raise ValueError("missing comparison")
        if key in ("accepted", "front", "reply", "last"):
            print(mode, queued, key, *(counts[k] for k in ("later", "earlier", "unclear")))
    for mask in ("overlap", "separate"):
        full = [(r, ts) for r, ts in groups if r["reader"] == mask and r["queued"] == 128]
        late = sum(t["receive"] > t["written"] for _, ts in full for t in ts)
        print(mode, mask, "receive after write resumption", late, "median client CPU µs/launch",
              round(median(r["clientCpuNs"] / r["cycles"] for r, _ in full) / 1000, 2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    data = list(map(json.loads, parser.parse_args().archive.read_text().splitlines()))
    print("order queue mark | candidate lower, higher, unclear")
    for mode, rows in split(data).items():
        audit(mode, rows)
