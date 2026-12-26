"""Run the fixed-body trials on the checked six-order lifetime schedule."""
import argparse
from functools import partial
import hashlib
from pathlib import Path
import socket
import time

from bench.representations.classification.run import pinned
from bench.representations.lifetime import run as schedule
from bench.representations.once import run

CASES = ("small", "fixed", "large_body", "split_body", "echo", "retained", "many", "mixed")
MIX = ("small", "fixed", "large_body", "split_body", "echo", "retained", "many", "one")
REPEAT = ("fixed", "large_body", "split_body", "mixed")
ORIGINAL = run.drive
PORT = 19738


def packets(case):
    # 100 Continue forces the server to receive the head before the body.
    # Two back-to-back sends alone can arrive together.
    split = case == "split_body"
    body = b"abc" if split else bytes(range(256)) * 16
    headers = b"X-Trace: one\r\nx-trace: two\r\nContent-Length: %d\r\n" % len(body)
    if split:
        headers += b"Expect: 100-continue\r\n"
    return [run.request(b"POST", b"/echo", headers + close) for close in (b"", b"Connection: close\r\n")], body


def drive(case, rounds):
    if case not in ("large_body", "split_body"):
        return ORIGINAL(case, rounds)
    heads, body = packets(case)
    split = case == "split_body"
    images = heads if split else [head + body for head in heads]
    samples, signatures = [], {}
    for _ in range(rounds):
        start = time.perf_counter_ns()
        with socket.create_connection(("127.0.0.1", run.PORT), 6) as peer, peer.makefile("rb") as reader:
            for i in range(run.PER_CONNECTION):
                last = i + 1 == run.PER_CONNECTION
                before = int(time.time())
                peer.sendall(images[last])
                if split:
                    assert reader.readline() == b"HTTP/1.1 100 Continue\r\n"
                    assert reader.readline() == b"\r\n"
                    peer.sendall(body)
                line = reader.readline()
                assert line.startswith(b"HTTP/1.1 200 ")
                headers, _ = run.read_fields(reader)
                assert run.values(headers, b"content-length") == [str(len(body)).encode()]
                assert b"transfer-encoding" not in headers and b"x-observed-note" not in headers
                assert [s.lower() for s in run.values(headers, b"connection")] == ([b"close"] if last else [])
                assert reader.read(len(body)) == body
                [stamp] = run.values(headers, b"date")
                assert any(stamp == run.date(t) for t in range(before - 1, int(time.time()) + 1))
                del headers[b"date"]
                key = (line, tuple(headers.items()))
                assert signatures.setdefault(last, key) == key
                if last:
                    assert reader.read(1) == b""
                now = time.perf_counter_ns()
                samples.append(now - start)
                start = now
    return samples, hashlib.sha256(repr(signatures).encode()).hexdigest()[:16]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--rounds", type=int, default=32)
    parser.add_argument("--server-cpu", type=int)
    subset = parser.add_mutually_exclusive_group()
    subset.add_argument("--repeat", action="store_true")
    subset.add_argument("--retained", action="store_true")
    parser.add_argument("--reuse", action="store_true", help="use reuse.patch as the after build")
    args = parser.parse_args()
    if not __debug__ or args.rounds < 8 or args.rounds % len(MIX):
        parser.error("enable assertions and use a positive multiple of eight")
    schedule.PORT = PORT
    schedule.MIX = list(MIX)
    schedule.CASES["csharp"] = REPEAT if args.repeat else CASES
    if args.retained:
        schedule.CASES["csharp"] = ("retained",)
    run.FIXED_PATHS["retained"] = b"/retained"
    run.CASES["retained"] = b"Content-Length: 3\r\n"
    run.drive = drive
    if args.server_cpu is not None:
        run.server = partial(pinned, run.server, args.server_cpu)
    if args.reuse:
        measure = run.measure

        def reuse(directory, engine, workload, rounds):
            if directory.name == "after":
                directory = directory.with_name("reuse")
            return measure(directory, engine, workload, rounds)

        run.measure = reuse
    schedule.compare(args.root.resolve(), "csharp", args.rounds)


if __name__ == "__main__":
    main()
