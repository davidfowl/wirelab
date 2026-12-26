"""Measure verified loopback exchanges with a second identical server as a control."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
from functools import partial
import hashlib
from itertools import permutations
from pathlib import Path
import socket
import sys
import time

from bench.representations.borrowing.run import MIX
from bench.representations.classification.run import drive_get, fields, pinned, run
from bench.representations.storage.mixed import mixed

ORDERS = tuple(permutations(("before", "after", "copy")))
TRAILERS = ("empty", "echo", "wide_trailer")
CASES = {
    "csharp": ("fresh_one", "one", "large", "absent", "fixed", "echo", "small", "mixed"),
    "blood": ("fresh_small", "small", "pipeline", "wide_first", "wide", "fixed", "echo", "mixed"),
    "rattle": ("fixed", *TRAILERS, "mixed"),
    "native": ("fixed", *TRAILERS, "mixed"),
}
PORT = 19709


def packets(case):
    """Include a checked successor after a wide line, or vary trailer length."""
    if case == "wide_first":
        return [run.request(b"GET", b"/", extra) for extra in
                (run.CASES["wide"], b"", b"Connection: close\r\n")]
    pair = b"X-Trace: one\r\nx-trace: two\r\nTransfer-Encoding: chunked\r\n"
    if case == "empty":
        declaration, trailer = b"", b""
    else:
        assert case == "wide_trailer"
        declaration = b"Trailer: X-Pad, X-Note\r\n"
        trailer = b"X-Pad: " + b"x" * 4096 + b"\r\nX-Note: end\r\n"
    payload = b"3\r\nabc\r\n0\r\n" + trailer + b"\r\n"
    return [run.request(b"POST", b"/echo", pair + declaration + close) + payload
            for close in (b"", b"", b"Connection: close\r\n")]


def sequence(case, rounds):
    data = packets(case)
    body = run.HELLO if case == "wide_first" else b"abc"
    notes = [b"yes"] if case == "wide_trailer" else []
    samples, signatures = [], {}
    for _ in range(rounds):
        start = time.perf_counter_ns()
        with socket.create_connection(("127.0.0.1", PORT), 6) as peer, peer.makefile("rb") as reader:
            for i in range(64):
                index = 0 if i == 0 else 2 if i == 63 else 1
                before = int(time.time())
                peer.sendall(data[index])
                line = reader.readline()
                assert line.startswith(b"HTTP/1.1 200 "), line
                headers, _ = run.read_fields(reader)
                assert run.values(headers, b"content-length") == [str(len(body)).encode()]
                assert b"transfer-encoding" not in headers
                assert run.values(headers, b"x-observed-note") == notes
                closes = [v.lower() for v in run.values(headers, b"connection")]
                assert closes == ([b"close"] if i == 63 else [])
                assert reader.read(len(body)) == body
                [stamp] = run.values(headers, b"date")
                assert any(stamp == run.date(t) for t in range(before - 1, int(time.time()) + 1))
                del headers[b"date"]
                key = (line, tuple(headers.items()))
                assert signatures.setdefault(index, key) == key
                if i == 63:
                    assert reader.read(1) == b""
                now = time.perf_counter_ns()
                samples.append(now - start)
                start = now
    return samples, hashlib.sha256(repr(signatures).encode()).hexdigest()[:16]


def compare(root, engine, rounds):
    fields()
    run.PORT = PORT
    drive = run.drive
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow("round,order,engine,case,build,n,cpu_ns,warm_kib,rss_kib,private_dirty_kib,p50_us,p99_us,signature".split(","))
    signatures = {}
    cases = CASES[engine]
    with ThreadPoolExecutor(max_workers=2) as clients:
        for cycle, order in enumerate(ORDERS):
            first = cycle % len(cases)
            for case in cases[first:] + cases[:first]:
                workload = case
                fresh = case.startswith("fresh_")
                run.PER_CONNECTION = 1 if fresh else 64
                run.drive = drive
                if fresh:
                    workload = case.removeprefix("fresh_")
                    run.drive = lambda name, count: drive(name, count * 16)
                elif case == "mixed":
                    run.drive = partial(mixed, clients=clients, drive=drive, names=MIX)
                elif case == "pipeline":
                    workload = "small"
                    run.drive = partial(drive_get, split=False)
                elif case in ("wide_first", "empty", "wide_trailer"):
                    run.drive = sequence
                for position, build in enumerate(order):
                    directory = "before" if build == "copy" else build
                    row = run.measure(root / directory, engine, workload, rounds)
                    assert row[0] == rounds * (16 if fresh else 64)
                    assert signatures.setdefault(case, row[-1]) == row[-1]
                    writer.writerow([cycle, position, engine, case, build, *row])
                    sys.stdout.flush()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("engine", choices=CASES)
    parser.add_argument("--rounds", type=int, default=64)
    parser.add_argument("--server-cpu", type=int)
    args = parser.parse_args()
    if not __debug__ or args.rounds < 8 or args.rounds % 8:
        parser.error("enable assertions and use multiples of eight connections")
    if args.server_cpu is not None:
        run.server = partial(pinned, run.server, args.server_cpu)
    compare(args.root.resolve(), args.engine, args.rounds)
