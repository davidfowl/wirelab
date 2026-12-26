"""Check held credit through partial uploads with the ordinary public adapters."""
import argparse
from contextlib import ExitStack
from hashlib import sha256
import json
import os
from pathlib import Path
import socket
import subprocess
from time import monotonic, monotonic_ns, sleep

from bench.library import process_clock
from bench.soak.run import LARGEST, PATTERN, checksum
from conformance.run import HOST, TIMEOUT, child, equal, fields, line, read_exact, reply

HERE = Path(__file__).parent
FIXED = 65536
CAPACITY = FIXED + LARGEST
SIZES = {"fixed": FIXED, "chunks": 98304}
PAYLOAD = {k: PATTERN[:n] for k, n in SIZES.items()}
SUM = {k: f"{len(data)} {checksum(data)}".encode() for k, data in PAYLOAD.items()}
FREE = b"GET /free HTTP/1.1\r\nHost: a\r\n\r\n"
POST = b"POST /sum HTTP/1.1\r\nHost: a\r\nExpect: 100-continue\r\n%s\r\n\r\n"
HEADS = {"fixed": POST % (b"Content-Length: %d" % FIXED),
         "chunks": POST % b"Transfer-Encoding: chunked"}


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def stamp():
    cpu, wait, _ = map(int, Path("/proc/thread-self/schedstat").read_text().split())
    return [monotonic_ns(), cpu, wait]


def connect(stack, port, proc):
    until = monotonic() + TIMEOUT
    while True:
        try:
            sock = stack.enter_context(socket.create_connection((HOST, port), TIMEOUT))
            return sock, stack.enter_context(sock.makefile("rb"))
        except ConnectionRefusedError:
            if proc.poll() is not None or monotonic() >= until:
                raise
            sleep(.01)


def available(peer):
    sock, reader = peer
    sock.sendall(FREE)
    equal(line(reader)[:13], b"HTTP/1.1 200 ", "budget response")
    headers = fields(reader)
    equal(headers.get(b"transfer-encoding"), None, "budget coding")
    size, = headers[b"content-length"]
    if not size.isdigit() or not 1 <= int(size) <= 12:
        raise ValueError("budget length")
    body = read_exact(reader, int(size))
    equal(body, str(int(body)).encode(), "available bytes")
    equal(len(body), int(size), "budget length")
    return int(body)


def sequence(port, proc, first):
    # A grant is a barrier before sending any body. Keep the probe connection
    # open so the same reader can observe both reservations and the refusal.
    with ExitStack() as stack:
        probe = connect(stack, port, proc)
        clock = process_clock(proc.pid)
        start = stamp()
        server = clock()
        free = [available(probe)]
        peers = {}
        for name, head in HEADS.items():
            sock, reader = peers[name] = connect(stack, port, proc)
            sock.sendall(head)
            reply(reader, {"status": 100})
            prefix = b"%x\r\n" % SIZES[name] if name == "chunks" else b""
            sock.sendall(prefix + PAYLOAD[name][:8192])
            free.append(available(probe))

        with ExitStack() as refusal:
            sock, reader = connect(refusal, port, proc)
            sock.sendall(POST % b"Content-Length: 1")
            reply(reader, {"status": 503, "length": 0, "fields": {"connection": "close"}}, b"")
            equal(reader.read(1), b"", "refused EOF")
        free.append(available(probe))

        # Keep the last fixed byte and the LF of the chunk terminator back.
        peers["fixed"][0].sendall(PAYLOAD["fixed"][8192:-1])
        peers["chunks"][0].sendall(PAYLOAD["chunks"][8192:] + b"\r\n0\r\n\r")
        free.append(available(probe))
        released = {}
        for name in (first, "chunks" if first == "fixed" else "fixed"):
            sock, reader = peers[name]
            sock.sendall(PAYLOAD[name][-1:] if name == "fixed" else b"\n")
            wanted = SUM[name]
            reply(reader, {"status": 200, "length": len(wanted)}, wanted)
            # A successor on this same socket is strictly after exchange
            # cleanup. A different socket could race the reservation's Drop.
            free.append(available(peers[name]))
            released[name] = wanted.decode()
        cpu = clock() - server
        return dict(first=first, free=free, sums=released, client=[start, stamp()], server_cpu_ns=cpu)


def trial(command, workers, first):
    with socket.socket() as sock:
        sock.bind((HOST, 0))
        port = sock.getsockname()[1]
    with child([*command, str(port), str(workers), str(CAPACITY)], port,
               stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc, proc.stdin:
        result = sequence(port, proc, first)
        proc.stdin.close()
        equal(proc.wait(timeout=TIMEOUT), 0, "server exit")
        equal(proc.stdout.read().splitlines(), [b"stopped"], "shutdown")
        return dict(workers=workers, drained=True, **result)


def expected(first):
    return [CAPACITY, LARGEST, 0, 0, 0, FIXED if first == "fixed" else LARGEST, CAPACITY]


def check(row):
    equal(row["free"], expected(row["first"]), "credit")
    equal(row["sums"], {k: v.decode() for k, v in SUM.items()}, "collected bodies")
    if row["drained"] is not True:
        raise ValueError("failed drain")
    a, b = row["client"]
    wall, cpu, queued = [y - x for x, y in zip(a, b, strict=True)]
    if (min(*a, *b) < 0 or min(cpu, queued) < 0 or wall <= 0 or
            not 0 < row["server_cpu_ns"] <= wall * 4):
        raise ValueError("invalid clocks")


def pins(name, app):
    if name == "Rattle":
        if not os.access(app, os.X_OK) or app.read_bytes() != app.with_suffix(".verdict").read_bytes():
            raise ValueError("native executable differs from verdict")
    if name == "C#":
        runtime = json.loads(app.with_suffix(".runtimeconfig.json").read_text())
        if runtime["runtimeOptions"]["configProperties"].get("System.GC.Server") is not True:
            raise ValueError("use the repository server GC setting")
        return [digest(app), digest(app.with_name("Http11.dll"))]
    return [digest(app)]


def capture(name, app, reverse):
    command = (["dotnet"] if name == "C#" else []) + [str(app.resolve())]
    hashes = pins(name, app)
    for workers in ([4, 1] if name == "Rattle" else [4]):
        for first in (reversed(SIZES) if reverse else SIZES):
            row = trial(command, workers, first)
            print(json.dumps(dict(name=name, hashes=hashes, **row), separators=(",", ":")), flush=True)
            check(row)
            equal(pins(name, app), hashes, "changed adapter")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name", choices=("C#", "Blood", "Rattle"))
    parser.add_argument("app", type=Path)
    parser.add_argument("--reverse", action="store_true")
    args = parser.parse_args()
    capture(args.name, args.app, args.reverse)
