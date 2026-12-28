"""Join worker announcements and final watcher polls to checked client streams."""
from argparse import ArgumentParser
from collections import Counter, defaultdict
import gzip
from hashlib import sha256
import json
import os
from pathlib import Path

from tests.server.admission.handover.run import percentile
from tests.server.admission.handover.window.watch.batch.qualification.parked.trace import capture, replay as history
from . import armed_reuse, public
from ..gates import require

PIN = "621239d7eefb3d5b6535873e4ea06b68a8072e0aaf57fcdc3c3515a822380266"


def record(binary, path):
    affinity = os.sched_getaffinity(0)
    with public.hosts(binary.resolve(), PIN) as apps, gzip.open(path, "xt") as out:
        try:
            for n, (_, case, _) in armed_reuse.order(False):
                try:
                    row = capture.sample(apps[n], case)
                    require(row.pop("sha256") == sha256(apps[n].read_bytes()).hexdigest(), "launcher changed")
                except (AssertionError, ValueError, OSError, RuntimeError) as error:
                    row = dict(failure=repr(error), case=case)
                row.update(watches=n, slots=8, sha256=sha256(binary.read_bytes()).hexdigest())
                print(json.dumps(row, separators=(",", ":")), file=out, flush=True)
                print(n, case, row.get("failure", row.get("error")), Counter(e[0] for e in row.get("events", [])), flush=True)
        finally:
            os.sched_setaffinity(0, affinity)


def decisions(row):
    # Only events on the same seat are serialized. A normal EOF, including
    # the readiness probe, can free a seat without an R or a C.
    seats, previous, admissions, offers, retired = {}, {}, {}, {}, {}
    for kind, part, place, began, *args in row["events"]:
        width = int(row["watches"])
        require(0 <= part < width and 0 <= place < 8 // width, "seat")
        seat = part, place
        last = previous.get(seat, 1)
        if kind == "A":
            port, stamp = args
            history.ordered([last, began, stamp])
            key = port, began
            require(0 < port <= 65535 and key not in admissions, "duplicate or missing peer")
            seats[seat] = key
            admissions[key] = stamp
        else:
            require(seat in seats and seats[seat][1] == began, "stale seat")
            key = seats[seat]
            if kind == "C":
                request, stamp = args
                history.ordered([last, stamp])
                offers[key] = request, stamp
                del seats[seat]
            else:
                require(kind in ("S", "R"), "unknown watcher mark")
                since, before, stamp = args
                history.ordered([began, since, before, stamp])
                history.ordered([last, before])
                if kind == "R":
                    retired[key] = before, stamp
                    del seats[seat]
        previous[seat] = stamp
    return admissions, offers, retired


def join(row, admissions, lifetimes):
    # Optional projection for repeated ephemeral ports. Never use the
    # order of worker log lines to resolve ambiguity.
    streams, previous = [], {}
    by_port = defaultdict(list)
    for key, stamp in admissions.items():
        by_port[key[0]].append((key, stamp))
    require(lifetimes or len(by_port) == len(admissions), "duplicate client port")
    start = min(events[0][1] for _, events in row["clients"])
    probe, = [key for key, stamp in admissions.items() if stamp < start]
    for port, events in sorted(row["clients"], key=lambda entry: entry[1][0][1]):
        begin = events[0][1]
        if port in previous:
            event, end = previous[port][-1]
            require(event in ("announced", "lost", "noticed") and end < begin, "overlapping lifetimes")
        previous[port] = events
        end = next(e[1] for e in events if e[0] in ("reply", "announced", "lost"))
        matches = [key for key, stamp in by_port[port] if begin <= key[1] <= stamp <= end]
        require(len(matches) == 1, "ambiguous admission")
        streams.append((matches[0], events))
    require({key for key, _ in streams} | {probe} == admissions.keys(), "unmatched admissions")
    return streams


def inspect(row, n, case, lifetimes=False):
    require("failure" not in row and row["sha256"] == PIN and row["slots"] == 8
            and (row["watches"], row["case"]) == (n, case), "wrong trace")
    admissions, offers, retired = decisions(row)
    streams = join(row, admissions, lifetimes)
    observations = history.repeated(dict(row, clients=streams), admissions, retired)
    require(row["cut"] == 0 and len(row["done"]) == 16, "cut or missing client")
    lag, closing, service = [], set(), []
    for key, events in streams:
        if events[-1][0] == "announced":
            closing.add(key)
            service.append((events[-1][1] - events[0][1]) / 1e6)
            require(key in offers, "no worker offer")
            request, stamp = offers[key]
            require(request == sum(e[0] in ("reply", "announced") for e in events)
                    and stamp >= events[-3][1], "wrong offer")
        for left, right in zip(events, events[1:]):
            if left[0] == "sleep":
                lag.append((right[1] - left[1] - left[2]) / 1e6)
    if service:
        require(abs(min(service) - row["shortest_ms"]) < .00001, "service clock")
    require(closing == offers.keys(), "offer without closing response")
    return len(offers), len(retired), percentile(lag, .99), observations


def replay(path, lifetimes=False):
    failed = False
    with gzip.open(path, "rt") as stream:
        for line, (n, (_, case, _)) in zip(stream, armed_reuse.order(False), strict=True):
            row = json.loads(line)
            print(n, case, *inspect(row, n, case, lifetimes))
            failed |= not row["passed"]
    return int(failed)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--capture", type=Path)
    parser.add_argument("--lifetimes", action="store_true")
    args = parser.parse_args()
    if args.capture:
        record(args.capture, args.path)
    raise SystemExit(replay(args.path, args.lifetimes))
