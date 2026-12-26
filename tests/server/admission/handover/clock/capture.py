"""Run the unchanged crowded workload and join failures to individual workers."""
import argparse
from collections import Counter
from contextlib import ExitStack
from hashlib import sha256
import json
import os
from pathlib import Path
from tempfile import TemporaryFile

from ..run import trial
from ....shutdown.competition import competition


def join(lines, clients):
    # A client port can be used again after close. Match by port and
    # connection interval. Never assign two accepts to a single attempt.
    by_port = {}
    active = {}
    for line in lines:
        stamp, slot, name, value = line.split()
        stamp, slot, value = int(stamp), int(slot), int(value)
        if name == "accept":
            if slot in active or value <= 0:
                raise ValueError("ambiguous accept")
            active[slot] = [(name, stamp, slot)]
            by_port.setdefault(value, []).append(active[slot])
        else:
            active[slot].append((name, stamp, value))
            if name == "leave":
                del active[slot]

    counts, selected = Counter(), []
    next_connect = {}
    for number in reversed(range(len(clients))):
        port, client = clients[number]
        start = client[0][1]
        limit = next_connect.get(port, 2**64)
        if start >= limit:
            raise ValueError("overlapping client connects")
        next_connect[port] = start
        matches = [w for w in by_port.get(port, ()) if start <= w[0][1] < limit]
        if len(matches) > 1:
            raise ValueError("ambiguous accept interval")
        worker = matches[0] if matches else []
        end = client[-1][0] if client else "pending"
        if end == "lost" and not any(event[0] == "reply" for event in client):
            end = "lost_new"
        counts[end] += 1
        if end in ("lost", "lost_new", "noticed") or any(x[0] == "notice" for x in worker):
            selected.append(dict(number=number, outcome=end, client=client, worker=worker))
    return dict(connections=len(clients), reused_ports=len(clients) - len(next_connect),
                endings=dict(counts), selected=selected[::-1])


def observe(program):
    clients = []
    with TemporaryFile(mode="w+") as log:
        result = trial(str(program), 16, 3, .05, 1, trace=clients, output=log)
        log.seek(0)
        try:
            return dict(result=result, **join(log, clients))
        except (ValueError, KeyError) as error:
            # Preserve the workload verdict even when stitching the timelines fails.
            return dict(result=result, join_error=type(error).__name__)


def capture(old, new, blocks, jobs):
    # One CPU, with and without additional runnable tasks. A process is
    # created per trial. Counterbalance build order within each load.
    builds = {"old": old, "new": new}
    hashes = {name: sha256(app.read_bytes()).hexdigest() for name, app in builds.items()}
    os.sched_setaffinity(0, {min(os.sched_getaffinity(0))})
    for block in range(blocks):
        for background in (jobs if block % 2 == 0 else jobs[::-1]):
            for name in (builds if block % 2 == 0 else reversed(builds)):
                with ExitStack() as stack:
                    for _ in range(background):
                        stack.enter_context(competition(True))
                    row = observe(builds[name])
                print(json.dumps(dict(block=block, jobs=background, build=name,
                                      sha256=hashes[name], **row), separators=(",", ":")), flush=True)
                if "join_error" in row:
                    raise ValueError("could not associate clients and workers")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("old", type=Path)
    parser.add_argument("new", type=Path)
    parser.add_argument("--blocks", type=int, default=2)
    parser.add_argument("--jobs", type=int, nargs="+", choices=range(5), default=[0, 1])
    args = parser.parse_args()
    if args.blocks < 1 or len(set(args.jobs)) != len(args.jobs):
        parser.error("use positive blocks and distinct loads")
    capture(args.old.resolve(), args.new.resolve(), args.blocks, args.jobs)
