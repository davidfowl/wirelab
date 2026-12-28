"""Round trips that cross the short reader and keep the next GET in order."""
import argparse
import json
import os
from pathlib import Path
import socket
from time import monotonic_ns

from comparison.boundary.run import receive
from tests.library.consumers import request
from .trial import PINS, require, run, verify

SIZES = (511, 512, 513, 8193) + (1 << 20,) * 8
ORDER = ("balance", "retain", "retain", "balance")


def trial(binary):
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    data = bytes(range(256)) * 4096
    cmd = [str(binary), str(port), "8", "512", "4"]
    with run.server(cmd, port) as proc, socket.create_connection(
            ("127.0.0.1", port), timeout=6) as peer, peer.makefile("rb") as reader:
        clock = run.process_clock(proc.pid)
        samples = []
        for i, size in enumerate(SIZES):
            # Unique paths require every PUT to create a distinct entry.
            key = f"/object-{i}".encode()
            fields = f"Content-Length: {size}\r\n".encode()
            body = data[:size]
            put = request(b"PUT", key, fields)
            get = request(b"GET", key, b"X-Padding: " + b"x" * 768 + b"\r\n")
            payload = put + body + get
            t, cpu = monotonic_ns(), clock()
            peer.sendall(payload)
            receive(reader, 201, b"")
            receive(reader, 200, body)
            samples.append([size, clock() - cpu, monotonic_ns() - t])
        return samples


def capture(path, folder):
    require(__debug__ and os.sched_getaffinity(0) == {0, 1, 2, 3}, "CPUs 0-3")
    binaries = {key: folder/key for key in ORDER}
    verify(binaries)
    with path.open("x") as stream:
        for key in ORDER:
            row = dict(arm=key, sha256=PINS[key], samples=trial(binaries[key]))
            print(json.dumps(row), file=stream, flush=True)
    verify(binaries)


def replay(lines):
    for key, line in zip(ORDER, lines, strict=True):
        row = json.loads(line)
        require(row["arm"] == key and row["sha256"] == PINS[key], "adapter")
        samples = row["samples"]
        for (size, cpu, ns), expected in zip(samples, SIZES, strict=True):
            require(size == expected and cpu >= 0 and ns > 0, "sample")
        large = samples[-8:]
        print(key, "8 MiB each way", *(round(sum(x[i] for x in large)/1e6, 3) for i in (1, 2)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--capture", type=Path)
    args = parser.parse_args()
    if args.capture:
        capture(args.path, args.capture.resolve())
    with args.path.open() as stream:
        replay(stream)
