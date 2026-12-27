"""Measure incumbent displacement while preserving every newly admitted connection."""
import argparse
from contextlib import ExitStack
from hashlib import sha256
import json
import os
from pathlib import Path
import selectors
import socket
import sys
from time import monotonic_ns as now, sleep

from bench.library import memory, process_clock
from tests.interop import server
from tests.library.idle_slots import Client, GET, SETTLE
from ....clock.replay import require

POLICIES = ("current", "bounded", "refill")
# No arrivals, below/at/above the single-turn budget, and one more
# than the original watcher's budget. Keep the listen backlog at 128.
CASES = ((8, 1), (16, 1), (16, 2), (16, 3), (128, 1), (512, 0),
         (512, 1), (512, 8), (512, 31), (512, 32), (512, 33), (512, 64), (512, 65))
WINDOW = 1_000_000_000


# Repeat the 512-slot boundary cases, varying only the per-turn ceiling
# between the two refill builds. Keep the original listener as a control.
WIDE = ("current", "refill", "wide")


def schedule(wide=False):
    policies = WIDE if wide else POLICIES
    for block in (0, 1):
        for slots, waiting in CASES:
            if wide and slots != 512:
                continue
            for policy in policies if block == 0 else policies[::-1]:
                yield block, slots, waiting, policy


def keep(fields):
    require(fields.get("Connection", "").lower() != "close", "unexpected announced close")


def trial(binary, slots, waiting):
    with socket.socket() as pick:
        pick.bind(("127.0.0.1", 0))
        port = pick.getsockname()[1]
    # Do not use the small listener helper, which adds a limit of eight.
    args = [str(binary), str(port)]
    if slots != 512:
        args.extend(["0", str(slots)])
    os.sched_setaffinity(0, {1})
    with server(args, port) as process, ExitStack() as stack:
        os.sched_setaffinity(0, {0})
        pid = process.pid
        clock = process_clock(pid)
        sleep(SETTLE)  # Let the socket used by the startup check retire.

        def connect():
            client = Client(port)
            stack.callback(client.close)
            return client

        owners = []
        begin = now()
        for i in range(slots):
            client = connect()
            keep(client.get())
            owners.append(client)
            if i == 0:
                sleep(.020)  # Give one peer an unambiguous lead.
        warm = now()
        sleep(SETTLE)  # Allow every successful exchange to age past 100 ms.
        require(not any(c.closed() for c in owners), "incumbent ended before pressure")
        pss = memory(pid, "smaps_rollup", "Pss")
        newcomers, stamps = [], []
        with selectors.DefaultSelector() as pending:
            start = now()
            cpu = clock()
            for i in range(waiting):
                before = now()
                new = connect()
                new.peer.sendall(GET)
                stamps.append([before - start, now() - start, None])
                pending.register(new.peer, selectors.EVENT_READ, i)
                newcomers.append(new)
            while pending.get_map():
                ready = pending.select(12)
                require(ready, "no progress verifying queued replies")
                for key, _ in ready:
                    pending.unregister(key.fileobj)
                    keep(newcomers[key.data].reply())
                    stamps[key.data][2] = now() - start
            cost = clock() - cpu

        # The newcomers retain their slots while we count closures. Each
        # remaining original socket must deliver another complete response.
        sleep(SETTLE)
        closed, live = [], []
        for i, client in enumerate(owners):
            if client.closed():
                closed.append(i)
            else:
                live.append(client)
        after = memory(pid, "smaps_rollup", "Pss")
        checked = 0
        for client in live + newcomers:
            keep(client.get())
            checked += 1
        require(process.poll() is None, "server exited")
        return dict(warm_ns=warm-begin, idle_ns=start-warm, stamps=stamps, closed=closed,
                    reused=checked, server_ns=cost, pss_kib=[pss, after],
                    peak_kib=memory(pid, "status", "VmHWM"))


def main(work, wide):
    require(__debug__ and os.sched_getaffinity(0) == {0, 1}, "pin to CPUs 0,1 and enable assertions")
    failed = False
    for block, slots, waiting, policy in schedule(wide):
        binary = work / policy / "examples/blood/probe"
        data = trial(binary, slots, waiting)
        print(json.dumps(dict(block=block, slots=slots, waiting=waiting, policy=policy,
                              sha256=sha256(binary.read_bytes()).hexdigest(), **data),
                         separators=(",", ":")), flush=True)
        failed |= any(end - begin >= WINDOW for begin, _, end in data["stamps"])
        failed |= len(data["closed"]) != waiting
    return int(failed)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("--wide", action="store_true")
    args = parser.parse_args()
    sys.exit(main(args.work.resolve(), args.wide))
