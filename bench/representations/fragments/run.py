"""Check exact reply bytes apart from Date before comparing fixed and ordinary routes."""
import argparse
from functools import partial
import hashlib
from pathlib import Path
import socket
import time

from bench.representations.specialize import alloc
from bench.representations.specialize.run import run, workload
from .build import LARGE, TEXT

FIXED = {
    "small": (b"GET", b"/", run.HELLO),
    "head": (b"HEAD", b"/", run.HELLO),
    "empty": (b"GET", b"/empty", b""),
    "unicode": (b"GET", b"/unicode", TEXT.encode()),
    "large": (b"GET", b"/large", LARGE.encode()),
}
SERIAL = ["small", "head", "large", "fixed", "echo"]
BATCH = ["small", "head"]
CONTROL = run.drive


def reply(reader, method, body, close, before):
    line = reader.readline()
    assert line.startswith(b"HTTP/1.1 200 ") and line.endswith(b"\r\n")
    lines = [line]
    fields = {}
    while True:
        raw = reader.readline()
        assert raw.endswith(b"\r\n")
        if raw == b"\r\n":
            break
        key, value = raw[:-2].split(b":", 1)
        key = key.lower()
        fields.setdefault(key, []).append(value.strip(b" \t"))
        lines.append(raw if key != b"date" else b"Date: <time>\r\n")
    [stamp] = fields[b"date"]
    assert any(stamp == run.date(t) for t in range(before - 1, int(time.time()) + 1))
    assert fields[b"content-length"] == [str(len(body)).encode()]
    assert b"transfer-encoding" not in fields
    assert [v.lower() for v in fields.get(b"connection", [])] == ([b"close"] if close else [])
    if method == b"GET":
        assert reader.read(len(body)) == body
    if close:
        assert reader.read(1) == b""
    return b"".join(lines)


def drive(case, rounds, *, size):
    if case not in FIXED:
        return CONTROL(case, rounds)
    method, path, body = FIXED[case]
    packets = [run.request(method, path, close) for close in (b"", b"Connection: close\r\n")]
    assert run.PER_CONNECTION % size == 0
    batches = [packets[0] * (size - 1) + packet for packet in packets]
    samples = []
    signatures = {}
    for _ in range(rounds):
        with socket.create_connection(("127.0.0.1", run.PORT), 6) as peer, peer.makefile("rb") as reader:
            for end in range(size, run.PER_CONNECTION + 1, size):
                last = end == run.PER_CONNECTION
                before = int(time.time())
                start = time.perf_counter_ns()
                peer.sendall(batches[last])
                for i in range(size):
                    close = last and i == size - 1
                    wire = reply(reader, method, body, close, before)
                    assert signatures.setdefault(close, wire) == wire
                    samples.append(time.perf_counter_ns() - start)
    return samples, hashlib.sha256(repr(signatures).encode()).hexdigest()[:16]


def check(root, engine):
    results = {}
    for version in ("before", "after"):
        folder = root / version
        cmd = ["dotnet", folder / "csharp/Example.dll"] if engine == "csharp" else [folder / engine]
        with run.server([*cmd, str(run.PORT)], run.PORT):
            for path, body in [(p, b) for m, p, b in FIXED.values() if m == b"GET"]:
                for methods in [(b"HEAD", b"GET"), (b"GET", b"HEAD")]:
                    with socket.create_connection(("127.0.0.1", run.PORT), 6) as peer, peer.makefile("rb") as r:
                        before = int(time.time())
                        peer.sendall(run.request(methods[0], path) +
                                     run.request(methods[1], path, b"Connection: close\r\n"))
                        for i, method in enumerate(methods):
                            key = (method, path, i)
                            wire = reply(r, method, body, i == 1, before)
                            assert results.setdefault(key, wire) == wire
    print(engine, len(results), "fixed responses matched across builds")


def pinned(server, cpu, command, *args, **kwargs):
    return server(["taskset", "-c", str(cpu), *command], *args, **kwargs)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("mode", choices=["serial", "pipeline", "alloc", "check"])
    parser.add_argument("--engine", choices=["csharp", "rust", "blood", "native"])
    parser.add_argument("--server-cpu", type=int)
    parser.add_argument("--rounds", type=int, default=64)
    parser.add_argument("--pairs", type=int, default=6)
    args = parser.parse_args()
    if not __debug__ or min(args.rounds, args.pairs) < 1:
        parser.error("enable assertions and use positive counts")
    if not args.engine and args.mode != "alloc":
        parser.error("choose one engine")
    workload()
    run.PORT = 19666
    if args.server_cpu is not None:
        run.server = partial(pinned, run.server, args.server_cpu)
    batch = args.mode == "pipeline"
    run.drive = partial(drive, size=16 if batch else 1)
    if args.mode == "alloc":
        run.CASES.update(dict.fromkeys(FIXED, b""))
        alloc.count(args.root / "meter")
    elif args.mode == "check":
        check(args.root, args.engine)
    else:
        run.compare(args.root / "before", args.root / "after", [args.engine],
                    BATCH if batch else SERIAL, args.pairs, args.rounds)
