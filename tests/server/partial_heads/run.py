"""Measure the uninstrumented Blood example with prompt and fragmented heads."""
import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
from time import monotonic_ns, sleep

from bench.library import process_clock
from tests.interop import server
from tests.library.quiet_connections import GET, HELLO, connect, response
from ..slow_replies.dispatch.capture import pss, schedule
from .build import PIN, POLICIES, SIZE_POLICIES, digest

PORT = 18097
ARMS = (*POLICIES, "repeat")
PEERS = 160
WARM = 20_000
COUNT = 40_000
PAUSE = .005
PREFIX = b"POST /echo HTTP/1.1\r\nHost: example.org\r\nContent-Length: 4\r\nX-Pad: "
END = b"\r\n\r\n"
# Stop after one byte, after a short field, then after a long one.
PIECES = (PREFIX[:1], PREFIX[1:], *(b"x" for _ in range(32)), *(b"y" * 128 for _ in range(32)))
SAMPLES = (1, 34, len(PIECES))


def prompt(pid, load):
    clock = process_clock(pid)
    args = (PORT, "/", len(HELLO), 4, 4, WARM, COUNT)
    with subprocess.Popen([load, *map(str, args)], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, text=True) as client:
        assert client.stdout.readline() == "ready\n"
        start = clock()
        client.stdin.write("go\n")
        client.stdin.flush()
        line = client.stdout.readline()
        cpu = clock() - start
        client.stdin.close()
        assert client.wait(30) == 0
    count, wall, p50, p99, dials = line.split(",")
    assert int(count) == COUNT
    return dict(load=digest(load), cpu_ns=cpu, wall_ns=int(wall), requests=COUNT,
                p50_us=float(p50), p99_us=float(p99), dials=int(dials), end_kib=pss(pid))


def fragmented(pid):
    clock = process_clock(pid)
    with ExitStack() as stack:
        peers = [stack.enter_context(connect(PORT)) for _ in range(PEERS)]
        for peer in peers:
            peer.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        probe = stack.enter_context(connect(PORT))
        reader = stack.enter_context(probe.makefile("rb"))
        probe.sendall(GET)
        response(reader, 200, HELLO)
        sleep(.05)
        memory = [pss(pid)]
        intervals = []
        start = clock()
        for step, part in enumerate(PIECES, 1):
            begin = monotonic_ns()
            for peer in peers:
                peer.sendall(part)
            sent = monotonic_ns()
            probe.sendall(GET)
            response(reader, 200, HELLO)
            done = monotonic_ns()
            sleep(PAUSE)
            awake = monotonic_ns()
            intervals.append([sent - begin, done - sent, awake - done])
            if step in SAMPLES:
                memory.append(pss(pid))
        partial = clock() - start
        for i, peer in enumerate(peers):
            peer.sendall(END + i.to_bytes(4, "big") + GET)
        for i, peer in enumerate(peers):
            with peer.makefile("rb") as stream:
                response(stream, 200, i.to_bytes(4, "big"))
                response(stream, 200, HELLO)
        cpu = clock() - start
        memory.append(pss(pid))
    return dict(cpu_ns=cpu, partial_ns=partial, pss_kib=memory, periods=intervals, peers=PEERS,
                bytes=sum(map(len, PIECES)), replies=2*PEERS + len(intervals))


def trial(root, case, n, arm, apart):
    path = root / "plain" / ("copy" if arm == "repeat" else arm)
    row = dict(pin=PIN, binary=digest(path), case=case, arm=arm, round=n,
               cpus=sorted(os.sched_getaffinity(0)), begin=monotonic_ns())
    cmd = [str(path), str(PORT)]
    if apart:
        cmd = ["taskset", "-c", "1", *cmd]
    with server(cmd, PORT) as proc:
        if apart:
            row["server_cpus"] = sorted(os.sched_getaffinity(proc.pid))
            assert row["cpus"] == [0] and row["server_cpus"] == [1]
        result = prompt(proc.pid, root / "load") if case == "prompt" else fragmented(proc.pid)
        assert proc.poll() is None
    assert row["binary"] == digest(path)
    print(json.dumps(dict(row, finish=monotonic_ns(), **result), separators=(",", ":")), flush=True)


if __name__ == "__main__":
    if not __debug__:
        sys.exit("run with assertions")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("case", choices=("fragments", "prompt"))
    parser.add_argument("--apart", action="store_true", help="pin server to CPU 1, run caller on CPU 0")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--size", action="store_true")
    group.add_argument("--rounded", action="store_true")
    args = parser.parse_args()
    arms = (*SIZE_POLICIES, "repeat") if args.size else ARMS
    if args.rounded:
        arms = ("copy", "rounded", "bounded", "repeat")
    for number, arm in schedule(arms):
        trial(args.root.resolve(), args.case, number, arm, args.apart)
