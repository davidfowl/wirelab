"""Send the next head as soon as the previous response has been checked."""
import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
import socket
import sys
from time import monotonic_ns as now, sleep

from bench.library import process_clock
from tests.library import large_replies as store
from ...slow_replies.dispatch.capture import TARGET, digest, pss, schedule
from ..after_large import PIN
from ..run import PAUSE, PEERS, PORT

ARMS = ("copy", "spare", "rounded", "repeat")
LEADS = {"small": store.SMALL, "below": store.LARGE[:32767],
         "at": store.LARGE[:32768], "large": store.LARGE}
NEXT, LAST = b"second", b"third-reply"
PROBE = b"probe-body"
KEYS = {b"/start": None, b"/next": NEXT, b"/last": LAST, b"/probe": PROBE}
START = store.request(b"GET", b"/start")
PAD = b"GET /next HTTP/1.1\r\nHost: local\r\nX-Pad: ".ljust(65, b"a")
PARTS = (PAD, *(b"b" for _ in range(32)), b"c"*64)
END = b"\r\n\r\n" + store.request(b"GET", b"/last")
PING = store.request(b"GET", b"/probe")
BATCH = 16


def measure(pid, lead, split, dials=None):
    clock = process_clock(pid)
    with ExitStack() as stack:
        with store.connect(PORT) as writer:
            for key, value in KEYS.items():
                store.exchange(writer, b"PUT", key, lead if value is None else value, 201, b"")

        def pair():
            if dials is not None:
                opened = now()
            peer = stack.enter_context(store.connect(PORT))
            if dials is not None:
                dials.append(now() - opened)
            peer.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            return peer, stack.enter_context(peer.makefile("rb"))

        dial = now()
        peers = [pair() for _ in range(PEERS)]
        caller, stream = pair()
        setup = now() - dial

        def probe():
            start = now()
            caller.sendall(PING)
            store.reply(stream, 200, PROBE)
            return now() - start

        probe()
        sleep(.05)
        memory = [pss(pid)]
        first = PARTS[0] if split else b"".join(PARTS) + END
        intervals, batches, leads = [], [], []
        origin = clock()
        start = batch = now()
        for i, (peer, reader) in enumerate(peers, 1):
            sent = now()
            peer.sendall(START)
            store.reply(reader, 200, lead)
            ready = now()
            peer.sendall(first)
            pushed = now()
            leads.append([ready - sent, pushed - ready])
            if i % BATCH == 0:
                batches.append([pushed - batch, probe()])
                batch = now()
        prefix_cpu = clock() - origin
        memory.append(pss(pid))
        prefix_wall = now() - start
        for part in PARTS[1:]:
            begin = now()
            if split:
                for peer, _ in peers:
                    peer.sendall(part)
            pushed = now()
            latency = probe()
            before = now()
            sleep(PAUSE)
            intervals.append([pushed - begin, latency, now() - before])
        interval_cpu = clock() - origin - prefix_cpu
        memory.append(pss(pid))
        if split:
            for peer, _ in peers:
                peer.sendall(END)
        for _, reader in peers:
            store.reply(reader, 200, NEXT)
            store.reply(reader, 200, LAST)
        elapsed = now() - start
        cpu = clock() - origin
        memory.append(pss(pid))
    return dict(peers=PEERS, replies=3*PEERS + len(intervals) + len(batches),
                setup=setup, elapsed=elapsed, prefix_wall=prefix_wall, cpu=cpu,
                prefix_cpu=prefix_cpu, interval_cpu=interval_cpu, memory=memory,
                leads=leads, batches=batches, intervals=intervals)


def trial(root, arm, number, lead, split, apart, trace, setup=False):
    binary = root / ("copy" if arm == "repeat" else arm)
    command = [str(binary), str(PORT)]
    launch = store.server
    if trace:
        from .diagnostic import capture
        launch = capture
    if apart:
        command[:0] = ["taskset", "-c", "1"]
    row = dict(pin=PIN, binary=digest(binary), arm=arm, round=number,
               lead=lead, split=split, cpus=sorted(os.sched_getaffinity(0)), begin=now())
    with launch(command, PORT) as result:
        proc = result[0] if trace else result
        row["server_cpus"] = sorted(os.sched_getaffinity(proc.pid))
        dials = [] if setup else None
        row.update(measure(proc.pid, LEADS[lead], split, dials))
        if dials is not None:
            row["dials"] = dials
        assert proc.poll() is None
    if trace:
        row["events"] = [e for e in result[1]() if e[0] == len(LEADS[lead])]
    assert digest(binary) == row["binary"]
    print(json.dumps(dict(row, finish=now()), separators=(",", ":")), flush=True)
    return max(t for _, t, *_ in row["batches"] + row["intervals"]) < TARGET


def cases(trace=False, shift=False, setup=False):
    # Reverse the order of the input patterns on even rounds.
    patterns = [(name, split) for name in LEADS for split in (False, True)]
    if setup:
        for n, arm in schedule(ARMS):
            yield arm, n, "large", True
    elif shift:
        for name in LEADS:
            yield "shift", 1, name, True
    elif trace:
        for name in LEADS:
            for arm in ARMS[:-1]:
                yield arm, 1, name, True
    else:
        launches = list(schedule(ARMS))
        for i in range(0, len(launches), len(ARMS)):
            for name, split in patterns:
                for n, arm in launches[i:i+len(ARMS)]:
                    yield arm, n, name, split
            patterns.reverse()


if __name__ == "__main__":
    if not __debug__:
        sys.exit("run with assertions")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--apart", action="store_true")
    mode.add_argument("--trace", action="store_true")
    mode.add_argument("--shift", action="store_true")
    parser.add_argument("--setup", action="store_true")
    args = parser.parse_args()
    if args.setup and (args.trace or args.shift):
        parser.error("setup uses the plain binaries")
    missed = []
    for case in cases(args.trace, args.shift, args.setup):
        if not trial(args.directory.resolve(), *case, args.apart, args.trace or args.shift, args.setup):
            missed.append(case)
    if missed:
        sys.exit(f"missed one-second probe deadline in {missed}")
