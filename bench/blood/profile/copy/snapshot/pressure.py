"""Pause six GETs before replacing a single key. Linux loopback only."""
import argparse
from contextlib import ExitStack
import fcntl
from itertools import permutations
import json
import os
from pathlib import Path
import re
import socket
from statistics import median
import struct
import termios
import time

from bench.library import memory, process_clock
from bench.scale.run import command
from comparison.boundary.run import TIMEOUT, read_head, receive
from tests.interop import server
from tests.library.consumers import request
from ...check import require
from ...run import digest
from ..run import PATH, PORT
from .replacement import GET, SIZE

READERS = 6
PREFIX = 64
CONTROL = 4096
ENGINES = ("current", "staged", "direct")
ADDRESS = ("127.0.0.1", PORT)


def schedule():
    for trial, order in enumerate(permutations(ENGINES), 1):
        for case in (("one", "six") if trial % 2 else ("six", "one")):
            for engine in order:
                yield trial, case, engine


def connect(stack, slow=False, *, address=ADDRESS):
    peer = stack.enter_context(socket.socket())
    peer.settimeout(TIMEOUT)
    if slow:
        # Limit only these clients. Do not change system TCP settings.
        peer.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 8192)
        peer.setsockopt(socket.IPPROTO_TCP, socket.TCP_MAXSEG, 1024)
    peer.connect(address)
    return peer


def put(peer, reader, data, status):
    head = request(b"PUT", PATH.encode(), f"Content-Length: {len(data)}\r\n".encode())
    payload = head + data
    start = time.perf_counter_ns()
    peer.sendall(payload)
    receive(reader, status, b"")
    return time.perf_counter_ns() - start


def pause(peer, expected):
    peer.sendall(GET)
    # Avoid buffering any body bytes beyond the counted prefix.
    with peer.makefile("rb", buffering=0) as raw:
        fields = read_head(raw, 200)
        assert fields.get_all("Content-Length") == [str(len(expected))]
        assert "Transfer-Encoding" not in fields
        data = bytearray()
        while len(data) < PREFIX:
            part = raw.read(PREFIX - len(data))
            assert part
            data.extend(part)
        assert data == expected[:PREFIX]


def sample(peers, *, port=PORT):
    # Linux IPv4 TCP tx_queue includes sent but unacknowledged data.
    # First read all server queues. Then count unread client bytes.
    # Overlap can double count, which weakens the bound conservatively.
    tx = {}
    for line in Path("/proc/self/net/tcp").read_text().splitlines()[1:]:
        local, remote, state, queues = line.split()[1:5]
        if local == f"0100007F:{port:04X}" and state == "01":
            addr, remote_port = remote.split(":")
            if addr == "0100007F":
                require(int(remote_port, 16) not in tx, "ambiguous server socket")
                tx[int(remote_port, 16)] = int(queues.split(":")[0], 16)
    pairs = []
    for peer in peers:
        queued = tx[peer.getsockname()[1]]
        unread, = struct.unpack("i", fcntl.ioctl(peer, termios.FIONREAD, bytes(4)))
        pairs.append([queued, unread])
    return pairs


def incomplete(pair, size):
    return PREFIX + sum(pair) < size


def run(binary, case, size):
    cmd = command("Blood", [binary.resolve(), str(PORT)], None, READERS + 1)
    values = [bytes((b + i) % 256 for b in range(256)) * (size // 256) for i in range(READERS + 1)]
    with server(["taskset", "-c", "0,1", *cmd], PORT) as proc, ExitStack() as stack:
        writer = connect(stack)
        ack = stack.enter_context(writer.makefile("rb"))
        peers = [connect(stack, True) for _ in range(READERS)]
        settings = [[s.getsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF),
                     s.getsockopt(socket.IPPROTO_TCP, socket.TCP_MAXSEG)] for s in peers]
        put(writer, ack, values[0], 201)
        writer.sendall(GET)
        receive(ack, 200, values[0])
        clock = process_clock(proc.pid)
        warm = memory(proc.pid, "smaps_rollup", "Pss")
        cpu = clock()
        put_ns = []
        if case == "one":
            for peer in peers:
                pause(peer, values[0])
        for i, peer in enumerate(peers):
            if case == "six":
                pause(peer, values[i])
            put_ns.append(put(writer, ack, values[i + 1], 204))

        # Observe the final published value while all six old replies are outstanding.
        writer.sendall(GET)
        receive(ack, 200, values[-1])
        held = memory(proc.pid, "smaps_rollup", "Pss")
        queues = sample(peers)
        for i, peer in enumerate(peers):
            expected = values[0 if case == "one" else i]
            with peer.makefile("rb") as reader:
                assert reader.read(size - PREFIX) == expected[PREFIX:]
                peer.sendall(GET)
                receive(reader, 200, values[-1])
        cpu = clock() - cpu
        end = memory(proc.pid, "smaps_rollup", "Pss")
        return dict(warm_kib=warm, held_kib=held, end_kib=end, cpu_ns=cpu, put_ns=put_ns,
                    settings=settings, queues=queues)


def validate(manifest, rows):
    require(manifest.keys() == set(ENGINES) and len(set(manifest.values())) == len(ENGINES)
            and all(re.fullmatch("[0-9a-f]{64}", v) for v in manifest.values()), "artifacts")
    for row, key in zip(rows, plan(), strict=True):
        trial, _, _ = key
        require(row.keys() == {"trial", "case", "engine", "size", "warm_kib", "held_kib",
                               "end_kib", "cpu_ns", "put_ns", "settings", "queues"}, key)
        require(type(row["trial"]) is int and (row["trial"], row["case"], row["engine"]) == key
                and type(row["size"]) is int and row["size"] == (SIZE if trial else CONTROL), key)
        require(len(row["put_ns"]) == len(row["settings"]) == len(row["queues"]) == READERS, key)
        values = [row[name] for name in ("warm_kib", "held_kib", "end_kib", "cpu_ns")]
        require(all(type(v) is int and v > 0 for v in values + row["put_ns"]), key)
        for name, minimum in (("settings", 1), ("queues", 0)):
            require(all(len(pair) == 2 and all(type(v) is int and v >= minimum for v in pair)
                        for pair in row[name]), key)


def report(path):
    artifacts, *rows = map(json.loads, path.read_text().splitlines())
    validate(artifacts, rows)
    for size in (CONTROL, SIZE):
        pairs = [pair for r in rows if r["size"] == size for pair in r["queues"]]
        bounds = [PREFIX + sum(pair) for pair in pairs]
        print(size, "bytes, incomplete", sum(incomplete(p, size) for p in pairs),
              "of", len(pairs), "upper bound range", min(bounds), max(bounds))
    print("case engine warm_KiB held_KiB end_KiB CPU_ms/batch PUT_median_ms PUT_max_ms")
    for case in ("one", "six"):
        groups = {}
        for engine in ENGINES:
            group = [r for r in rows if r["trial"] and r["case"] == case and r["engine"] == engine]
            groups[engine] = group
            pss = [median(r[k] for r in group) for k in ("warm_kib", "held_kib", "end_kib")]
            puts = [v for r in group for v in r["put_ns"]]
            costs = [median(r["cpu_ns"] for r in group), median(puts), max(puts)]
            print(case, engine, *pss, *(round(v / 1e6, 2) for v in costs))
        for other in ("current", "staged"):
            saved = [b["held_kib"] - a["held_kib"]
                     for a, b in zip(groups["direct"], groups[other], strict=True)]
            print(other, "minus direct, held KiB", *saved, "median", median(saved))
    print("socket settings (receive buffer, MSS)", sorted({tuple(s) for r in rows for s in r["settings"]}))


def plan():
    for engine in ENGINES:
        yield 0, "six", engine
    yield from schedule()


def capture(args):
    os.sched_setaffinity(0, {2, 3})
    paths = {k: getattr(args, k) for k in ENGINES}
    print(json.dumps({k: digest(v) for k, v in paths.items()}), flush=True)
    for trial, case, engine in plan():
        size = SIZE if trial else CONTROL
        row = run(paths[engine], case, size)
        print(json.dumps(dict(trial=trial, case=case, engine=engine, size=size, **row)), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path)
    for name in ENGINES:
        parser.add_argument("--" + name, type=Path)
    args = parser.parse_args()
    if args.report:
        report(args.report)
    elif not __debug__ or not all(getattr(args, k) for k in ENGINES):
        parser.error("supply all three store builds and run without -O")
    else:
        capture(args)
