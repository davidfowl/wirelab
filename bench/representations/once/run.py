"""Compare fresh Linux server processes on identical checked loopback exchanges."""
import argparse
import csv
import hashlib
import os
from pathlib import Path
import socket
from statistics import median
import sys
import time

from bench.library import date, memory, process_clock
from comparison.boundary.sections import read_fields, values
from tests.interop import server
from tests.library.consumers import HELLO, request

PER_CONNECTION = 64
PORT = 19647
CASES = {
    "small": b"",
    "many": b"X-Extra: abcdefghijklmnop\r\n" * 32,
    "wide": b"X-Pad: " + b"x" * 4096 + b"\r\n",
    "echo": b"Transfer-Encoding: chunked\r\nTrailer: X-Note\r\n",
}
FIXED_PATHS = {"fixed": b"/echo"}
CHUNKED = b"3\r\nabc\r\n0\r\nX-Note: end\r\n\r\n"


def drive(case, rounds):
    echo = case == "echo" or case in FIXED_PATHS
    path = FIXED_PATHS.get(case, b"/echo" if echo else b"/")
    body = b"abc" if echo else HELLO
    payload = CHUNKED if case == "echo" else (body if echo else b"")
    packets = [request(b"POST" if echo else b"GET", path,
                       CASES[case] + close) + payload
               for close in (b"", b"Connection: close\r\n")]
    samples = []
    signatures = {}
    for _ in range(rounds):
        start = time.perf_counter_ns()
        with socket.create_connection(("127.0.0.1", PORT), 6) as peer, peer.makefile("rb") as r:
            for i in range(PER_CONNECTION):
                last = i == PER_CONNECTION - 1
                before = int(time.time())
                peer.sendall(packets[last])
                line = r.readline()
                assert line.startswith(b"HTTP/1.1 200 "), line
                fields, _ = read_fields(r)
                assert values(fields, b"content-length") == [str(len(body)).encode()]
                assert b"transfer-encoding" not in fields
                assert values(fields, b"x-observed-note") == ([b"yes"] if case == "echo" else [])
                assert [v.lower() for v in values(fields, b"connection")] == ([b"close"] if last else [])
                assert r.read(len(body)) == body
                after = int(time.time())
                [stamp] = values(fields, b"date")
                assert any(stamp == date(t) for t in range(before - 1, after + 1))
                del fields[b"date"]
                key = (line, tuple(fields.items()))
                assert signatures.setdefault(last, key) == key
                if last:
                    assert r.read(1) == b""
                now = time.perf_counter_ns()
                samples.append(now - start)
                start = now
    return samples, hashlib.sha256(repr(signatures).encode()).hexdigest()[:16]


def measure(root, engine, case, rounds):
    cmd = ["dotnet", root / "csharp/Example.dll"] if engine == "csharp" else [root / engine]
    with server([*cmd, str(PORT)], PORT, env=dict(os.environ, DOTNET_TieredCompilation="0")) as proc:
        cpu = process_clock(proc.pid)
        _, expected = drive(case, 16)
        warm = memory(proc.pid, "smaps_rollup", "Rss")
        start = cpu()
        times, signature = drive(case, rounds)
        elapsed = cpu() - start
        rss = memory(proc.pid, "smaps_rollup", "Rss")
        private = memory(proc.pid, "smaps_rollup", "Private_Dirty")
        assert expected == signature and proc.poll() is None and elapsed > 0
    times.sort()
    n = len(times)
    return (n, round(elapsed / n, 1), warm, rss, private,
            round(median(times) / 1000, 2), round(times[(99*n-1)//100] / 1000, 2), signature)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument("--pairs", type=int, default=6)
    parser.add_argument("--rounds", type=int, default=128)
    parser.add_argument("--engines", nargs="+", default=["csharp", "blood", "rust"],
                        choices=["csharp", "blood", "rust", "native"])
    parser.add_argument("--cases", nargs="+", choices=list(CASES), default=list(CASES))
    args = parser.parse_args()
    if not __debug__ or min(args.pairs, args.rounds) < 1:
        parser.error("Use positive counts with assertions enabled")
    compare(args.before, args.after, args.engines, args.cases, args.pairs, args.rounds)


def compare(before, after, engines, cases, pairs=6, rounds=64):
    builds = {"before": before, "after": after}
    out = csv.writer(sys.stdout, lineterminator="\n")
    out.writerow("pair,engine,case,build,n,cpu_ns,warm_kib,rss_kib,private_dirty_kib,p50_us,p99_us,signature".split(","))
    results = {}
    for pair in range(pairs):
        for engine in engines:
            for case in cases[pair % len(cases):] + cases[:pair % len(cases)]:
                order = ["before", "after"]
                if pair % 2:
                    order.reverse()
                for build in order:
                    row = measure(builds[build], engine, case, rounds)
                    assert results.setdefault((engine, case), row[-1]) == row[-1]
                    out.writerow((pair, engine, case, build, *row))
                    sys.stdout.flush()


if __name__ == "__main__":
    main()
