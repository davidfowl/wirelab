"""Stagger new connections and independent, voluntary departures on a full Blood listener."""
import argparse
from contextlib import ExitStack
from hashlib import sha256
import json
import os
from pathlib import Path
from selectors import DefaultSelector, EVENT_READ
import socket
import subprocess
import sys
from time import monotonic_ns as now, process_time_ns, sleep

from bench.library import memory, process_clock
from tests.interop import server
from tests.library.idle_slots import Client, GET, SETTLE
from ..run import keep, require, WINDOW

MS = 1_000_000
# Milliseconds from a common start. Positive counts are new clients,
# negative counts are the youngest original clients ending their sessions.
CASES = {
    "empty": ((0, -4),),
    "one": ((0, 1),),
    "before": ((0, 4), (20, -2), (230, 4), (250, -2)),
    "between": ((0, 4), (200, -4), (280, 4)),
    "after": ((0, 4), (250, 4), (500, -4)),
    "cross": ((0, 8), (110, -4), (130, 8), (155, -4)),
}
ORDER = ("current", "wide", "wide", "current", "instrumented")
SLOTS = 512


def exercise(binary, plan):
    with socket.socket() as pick:
        pick.bind(("127.0.0.1", 0))
        port = pick.getsockname()[1]
    os.sched_setaffinity(0, {1})
    # Stop the server before releasing the remaining sockets. This keeps
    # teardown events out of the trace without suppressing mid-trial EOF.
    with ExitStack() as stack, server([str(binary), str(port)], port) as proc:
        os.sched_setaffinity(0, {0})
        sleep(SETTLE)
        clock = process_clock(proc.pid)

        def connect():
            peer = Client(port)
            stack.callback(peer.close)
            return peer

        owners = []
        for _ in range(SLOTS):
            peer = connect()
            keep(peer.get())
            owners.append(peer)
        sleep(SETTLE)
        require(not any(p.closed() for p in owners), "early closure")
        initial = memory(proc.pid, "smaps_rollup", "Pss")
        arrivals, departures, guests = [], [], []
        with DefaultSelector() as pending:
            cpu, driver, base = clock(), process_time_ns(), now()
            for delay, delta in (*plan, (None, 0)):
                until = base + (delay * MS if delay is not None else 12 * WINDOW)
                while now() < until:
                    if not delta and not pending.get_map():
                        break
                    for key, _ in pending.select(max(0, until - now()) / 1e9):
                        pending.unregister(key.fileobj)
                        keep(guests[key.data].reply())
                        arrivals[key.data][-1] = now() - base
                for _ in range(delta):
                    begin = now() - base
                    peer = connect()
                    peer.peer.sendall(GET)
                    arrivals.append([begin, now() - base, None])
                    pending.register(peer.peer, EVENT_READ, len(guests))
                    guests.append(peer)
                for _ in range(-delta):
                    peer = owners.pop()
                    require(not peer.closed(), "retired a scheduled departure")
                    begin = now() - base
                    peer.close()
                    departures.append([begin, now() - base])
            require(not pending.get_map(), "unfinished arrival")
        # Charge the server for processing late EOF, even in the case
        # with departures only. Exclude subsequent survivor GETs.
        sleep(SETTLE)
        cost, client = clock() - cpu, process_time_ns() - driver
        done = now() - base
        closed = [i for i, peer in enumerate(owners) if peer.closed()]
        after = memory(proc.pid, "smaps_rollup", "Pss")
        survivors = [peer for i, peer in enumerate(owners) if i not in closed]
        for peer in survivors + guests:
            keep(peer.get())
        require(proc.poll() is None, "listener stopped")
        return dict(base=base, arrivals=arrivals, departures=departures, closed=closed,
                    served=len(survivors) + len(guests), server_ns=cost, client_ns=client, elapsed_ns=done,
                    pss_kib=[initial, after], peak_kib=memory(proc.pid, "status", "VmHWM"))


def capture(binary, case, diagnostic):
    if not diagnostic:
        return exercise(binary, CASES[case])
    # The server writes to its child's stdout. The client prints the
    # summary only after the server has terminated.
    output = subprocess.check_output([sys.executable, "-B", "-m", __spec__.name, str(binary),
                                      "--child", case], text=True)
    *lines, result = output.splitlines()
    row = json.loads(result)
    events = [[k, int(i), int(t) - row["base"]] for k, i, t in map(str.split, lines)]
    require([e[0] for e in events[:2]] == ["A", "D"] and events[0][1] == events[1][1], "startup")
    warm = events[2:2 + SLOTS]
    require(all(k == "A" and stamp < 0 for k, _, stamp in warm), "warmup")
    row.update(owners=[i for _, i, _ in warm], events=events[2 + SLOTS:])
    return row


def run(work):
    require(__debug__ and os.sched_getaffinity(0) == {0, 1}, "enable assertions and use CPUs 0,1")
    failed = False
    for block, policy in enumerate(ORDER):
        binary = work / policy / "examples/blood/probe"
        for case in CASES:
            os.sched_setaffinity(0, {0, 1})
            row = capture(binary, case, policy == "instrumented")
            row.update(case=case, policy=policy, block=block, sha256=sha256(binary.read_bytes()).hexdigest())
            print(json.dumps(row, separators=(",", ":")), flush=True)
            failed |= len(row["closed"]) > len(row["arrivals"])
            failed |= any(end - start >= WINDOW for start, _, end in row["arrivals"])
    return int(failed)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("--child", choices=CASES)
    args = parser.parse_args()
    if args.child:
        print(json.dumps(exercise(args.work, CASES[args.child])))
    else:
        sys.exit(run(args.work.resolve()))
