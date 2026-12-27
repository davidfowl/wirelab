"""Run repeated waves on one default listener, with real departures and no retries."""
import argparse
from contextlib import ExitStack
from hashlib import sha256
import json
import os
from pathlib import Path
from selectors import DefaultSelector, EVENT_READ
import socket
import sys
from time import monotonic_ns as now, process_time_ns, sleep

from bench.library import memory, process_clock
from tests.interop import server
from tests.library.idle_slots import Client, GET, SETTLE
from .....clock.replay import require
from ..run import keep, WINDOW

CAPACITY = 512
MS = 1_000_000
# (new clients, newest originals leaving voluntarily, delay after all sends in ms)
CASES = ((0, 0, 0), (8, 0, 0), (8, 4, 20), (8, 8, 20), (8, 8, 220))
CYCLES = 6
ORDER = ("current", "wide", "wide", "current")
REST = 180
# Six offsets spanning the watcher's 100 ms interval, still averaging 180 ms.
OFFSETS = (-42, -25, -8, 8, 25, 42)
DRAIN = 80


def rest(cycle, vary):
    return REST + (OFFSETS[cycle] if vary else 0)


def launch(binary, policy, block, vary, *, phases=False, restore_first=False, cycles=range(CYCLES)):
    with socket.socket() as pick:
        pick.bind(("127.0.0.1", 0))
        port = pick.getsockname()[1]
    os.sched_setaffinity(0, {1})
    with server([str(binary), str(port)], port) as proc, ExitStack() as cleanup:
        os.sched_setaffinity(0, {0})
        sleep(SETTLE)
        clock = process_clock(proc.pid)

        def connect():
            c = Client(port)
            cleanup.callback(c.close)
            return c

        def fill():
            c = connect()
            keep(c.get())
            return c

        peers = [fill() for _ in range(CAPACITY)]
        samples = []
        start, host, cpu = now(), process_time_ns(), clock()

        def stamp(name):
            # The client samples cumulative process clocks. Work still in
            # flight at a boundary gets charged when it actually runs.
            marks[name] = [clock() - cpu, process_time_ns() - host, now() - start]

        pss = [memory(proc.pid, "smaps_rollup", "Pss")]
        for cycle in cycles:
            for arrivals, leaving, delay in CASES:
                if phases:
                    marks = {}
                    stamp("start")
                sleep(rest(cycle, vary) / 1000)
                require(not any(c.closed() for c in peers), "loss between waves")
                newcomers, stamps = [], []
                originals = peers[:CAPACITY - leaving]
                departing = peers[CAPACITY - leaving:]
                if phases:
                    stamp("send")
                base = now()
                departure = None
                with DefaultSelector() as pending:
                    for i in range(arrivals):
                        begin = now()
                        new = connect()
                        new.peer.sendall(GET)
                        stamps.append([begin - base, now() - base, None])
                        pending.register(new.peer, EVENT_READ, i)
                        newcomers.append(new)
                    due = stamps[-1][1] + delay * MS if leaving else None
                    while pending.get_map() or departing:
                        elapsed = now() - base
                        require(elapsed < 12_000 * MS, "no admission progress")
                        if departing and elapsed >= due:
                            require(not any(c.closed() for c in departing), "departure already closed")
                            began = now() - base
                            for c in departing:
                                c.close()
                            departure = [began, now() - base]
                            departing = []
                            continue
                        timeout = (due - elapsed) if departing else 12_000 * MS - elapsed
                        for key, _ in pending.select(timeout / 1e9):
                            pending.unregister(key.fileobj)
                            keep(newcomers[key.data].reply())
                            stamps[key.data][2] = now() - base

                if phases:
                    stamp("settle")
                sleep(DRAIN / 1000)
                scan = now() - base
                closed, live = [], []
                for index, peer in enumerate(originals):
                    if peer.closed():
                        closed.append(index)
                        peer.close()
                    else:
                        live.append(peer)
                returning = live + newcomers
                peers = list(returning)
                extra = reused = 0
                # Keep the same client list and GET count in both orders.
                # Replacements never get credit for a successful reuse.
                for stage in (("restore", "reuse") if restore_first else ("reuse", "restore")):
                    if phases:
                        stamp(stage)
                    if stage == "reuse":
                        for peer in returning:
                            keep(peer.get())
                            reused += 1
                    else:
                        while len(peers) < CAPACITY:
                            peers.append(fill())
                            extra += 1
                if phases:
                    stamp("end")
                require(len(peers) == CAPACITY and proc.poll() is None, "capacity or process changed")
                samples.append(dict(start=base-start, departures=leaving, delay=delay, stamps=stamps,
                                    departure=departure, scan=scan, closed=closed, reused=reused,
                                    extra=extra, end=now()-base))
                if phases:
                    samples[-1]["marks"] = marks
            pss.append(memory(proc.pid, "smaps_rollup", "Pss"))
        return dict(policy=policy, block=block, pid_cpu_ns=clock()-cpu, client_ns=process_time_ns()-host,
                    elapsed_ns=now()-start, pss_kib=pss, peak_kib=memory(proc.pid, "status", "VmHWM"),
                    sha256=sha256(binary.read_bytes()).hexdigest(), waves=samples)


def main(work, vary):
    require(__debug__ and os.sched_getaffinity(0) == {0, 1}, "enable assertions and pin to 0,1")
    failed = False
    for i, policy in enumerate(ORDER):
        row = launch(work / policy / "examples/blood/probe", policy, i // 2, vary)
        print(json.dumps(row, separators=(",", ":")), flush=True)
        for wave in row["waves"]:
            failed |= len(wave["closed"]) > len(wave["stamps"])
            failed |= any(t - b >= WINDOW for b, _, t in wave["stamps"])
    return int(failed)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("--vary", action="store_true")
    args = parser.parse_args()
    sys.exit(main(args.work.resolve(), args.vary))
