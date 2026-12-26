"""Compare serial or batched field-heavy exchanges on identical endpoint consumers."""
import argparse
from functools import partial
import hashlib
from pathlib import Path
import socket
import time

from bench.representations.storage.run import configure, alloc, run

SERIAL = ["small", "many", "near", "long", "wide", "one", "fixed", "echo"]
BATCH = ["small", "many", "near", "long"]
SPLIT = ["near", "long"]


def fields():
    configure()
    names = [b"HosX", b"ExpecX", b"UpgradX", b"ConnectioX", b"Content-LengtX",
             b"Transfer-EncodinX", b"X-TracX", b"User-AgenX"]
    run.CASES["near"] = b"".join(name + b": abc\r\n" for name in names) * 4
    run.CASES["long"] = (b"X-" + b"aB" * 511 + b": abc\r\n") * 4


def drive_get(case, rounds, *, split):
    """Latency runs from the common batch submission to each checked reply."""
    size = 1 if split else 16
    assert case in (SPLIT if split else BATCH) and run.PER_CONNECTION % size == 0
    packets = [run.request(b"GET", b"/", run.CASES[case] + close)
               for close in (b"", b"Connection: close\r\n")]
    batches = [packets[0] * (size - 1) + packet for packet in packets]
    cut = packets[0].index(run.CASES[case]) + run.CASES[case].index(b":") if split else 0
    samples = []
    signatures = {}
    for _ in range(rounds):
        with socket.create_connection(("127.0.0.1", run.PORT), 6) as peer, peer.makefile("rb") as reader:
            if split:
                peer.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            for end in range(size, run.PER_CONNECTION + 1, size):
                final = end == run.PER_CONNECTION
                before = int(time.time())
                start = time.perf_counter_ns()
                if split:
                    peer.sendall(batches[final][:cut])
                peer.sendall(batches[final][cut:])
                for i in range(size):
                    last = final and i == size - 1
                    line = reader.readline()
                    assert line.startswith(b"HTTP/1.1 200 "), line
                    headers, _ = run.read_fields(reader)
                    assert run.values(headers, b"content-length") == [str(len(run.HELLO)).encode()]
                    assert b"transfer-encoding" not in headers
                    assert [v.lower() for v in run.values(headers, b"connection")] == ([b"close"] if last else [])
                    assert reader.read(len(run.HELLO)) == run.HELLO
                    [stamp] = run.values(headers, b"date")
                    assert any(stamp == run.date(t) for t in range(before - 1, int(time.time()) + 1))
                    del headers[b"date"]
                    key = (line, tuple(headers.items()))
                    assert signatures.setdefault(last, key) == key
                    if last:
                        assert reader.read(1) == b""
                    samples.append(time.perf_counter_ns() - start)
    return samples, hashlib.sha256(repr(signatures).encode()).hexdigest()[:16]


def pinned(server, cpu, command, *args, **kwargs):
    return server(["taskset", "-c", str(cpu), *command], *args, **kwargs)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("mode", choices=["serial", "pipeline", "split", "alloc"])
    parser.add_argument("--engine", choices=["csharp", "rust", "blood", "native"])
    parser.add_argument("--server-cpu", type=int)
    parser.add_argument("--rounds", type=int, default=64)
    parser.add_argument("--pairs", type=int, default=6)
    args = parser.parse_args()
    if not __debug__ or min(args.rounds, args.pairs) < 1:
        parser.error("enable assertions and use positive counts")
    fields()
    if args.server_cpu is not None:
        run.server = partial(pinned, run.server, args.server_cpu)
    if args.mode == "alloc":
        alloc.count(args.root / "meter")
    else:
        if not args.engine:
            parser.error("choose one engine")
        cases = SERIAL
        if args.mode != "serial":
            split = args.mode == "split"
            run.drive = partial(drive_get, split=split)
            cases = SPLIT if split else BATCH
        run.compare(args.root / "before", args.root / "after", [args.engine], cases, args.pairs, args.rounds)
