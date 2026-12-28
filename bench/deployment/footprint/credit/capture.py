"""Separate decoded-body admission from process memory across upload waves."""
from contextlib import ExitStack, contextmanager
import argparse
import json
import os
from pathlib import Path
import resource
import socket
import time

from conformance.run import HOST, TIMEOUT, equal, reply
from ..board.nginx.capture import base, pace, quota, require, retained

HERE = Path(__file__).resolve().parent
BIN = HERE / "bin/Release/net11.0"
MIB = 1 << 20
PEERS = 8
WAVES = 4
QUIET_NS = 1_000_000_000
BLOCK = 64 << 10
ADDRESS = (HOST, base.PORT)
HEALTH = b"GET /health HTTP/1.1\r\nHost: example.org\r\nConnection: close\r\n\r\n"


def schedule():
    # Each combination occupies each position once and follows each other arm once.
    arms = [(MIB, "fixed"), (MIB, "chunked"), (16 * MIB, "chunked"), (16 * MIB, "fixed")]
    for batch, order in enumerate(((0, 1, 3, 2), (1, 2, 0, 3), (2, 3, 1, 0), (3, 0, 2, 1)), 1):
        for index in order:
            yield batch, *arms[index]


def builds(folder):
    return {name: base.digest(folder / name) for name in ("Credit.dll", "Http11.dll", "Credit.runtimeconfig.json")}


def head(i, size, encoding, prefix="/"):
    framing = f"Content-Length: {size}" if encoding == "fixed" else "Transfer-Encoding: chunked"
    return (f"POST {prefix}{i} HTTP/1.1\r\nHost: example.org\r\nConnection: close\r\n"
            f"Expect: 100-continue\r\n{framing}\r\n\r\n").encode("ascii")


@contextmanager
def connect(request):
    with socket.create_connection(ADDRESS, TIMEOUT) as peer, peer.makefile("rb") as reader:
        peer.sendall(request)
        yield peer, reader


def finish(peer, reader, status):
    body = b"ok" if status == 200 else b""
    reply(reader, {"status": status, "length": len(body), "fields": {"connection": "close"}}, body)
    equal(reader.read(1), b"", "EOF")
    return status


def command(proc, name):
    proc.stdin.write(name + "\n")
    proc.stdin.flush()
    return json.loads(base.run.line(proc))


def wave(proc, ids, clock, size, encoding, *, observe=None, prefix="/"):
    def sample(name="sample"):
        point = command(proc, name)
        point.update(cpu_ns=clock(), pss=base.pss(ids), wall_ns=time.monotonic_ns() - origin)
        return point

    # Prepare client data outside the measured window. The requests share
    # the same write boundaries for content in both encodings.
    blocks = [bytes([i]) * BLOCK for i in range(1, PEERS + 1)]
    chunked = encoding == "chunked"
    chunk = f"{BLOCK:x}\r\n".encode("ascii")
    if chunked:
        blocks = [chunk + data + b"\r\n" for data in blocks]
    throttles = pace.throttling()
    origin = time.monotonic_ns()
    initial = sample()
    if observe:
        observe("initial", initial)
    marks = [["initial", initial["free"]]]
    with ExitStack() as stack:
        clients = []
        for i in range(1, PEERS + 1):
            peer, reader = stack.enter_context(connect(head(i, size, encoding, prefix)))
            reply(reader, {"status": 100})
            clients.append((peer, reader))
            marks.append(["admitted", i, command(proc, "sample")["free"]])
        heads = sample()
        if observe:
            observe("heads", heads)
        for _ in range(size // BLOCK):
            for (peer, _reader), data in zip(clients, blocks, strict=True):
                peer.sendall(data)
        if chunked:
            for peer, _reader in clients:
                peer.sendall(b"0\r\n\r\n")
        held = sample("held")
        marks.append(["held", held["free"]])
        # RFC 9110 §10.1.1. Expect a final refusal without sending the
        # additional byte. A request without content can still make progress.
        before = time.monotonic_ns()
        with connect(head(9, 1, "fixed", prefix)) as extra:
            status = finish(*extra, 503)
        refusal_ns = time.monotonic_ns() - before
        marks.append(["refused", status, command(proc, "sample")["free"]])
        with connect(HEALTH) as health:
            status = finish(*health, 200)
        marks.append(["health", status, command(proc, "sample")["free"]])
        command(proc, "release")
        for client in clients:
            finish(*client, 200)
        marks.append(["completed", len(clients)])
    returned = sample("free")
    marks.append(["returned", returned["free"]])
    if observe:
        observe("returned", returned)
    retained.drained(ids)
    if observe:
        observe("drained", None)
    time.sleep(QUIET_NS / 1e9)
    quiet = sample()
    if observe:
        observe("quiet", quiet)
    require(proc.poll() is None and base.identity(proc.pid) == ids, "process changed")
    delta = pace.throttling()
    delta.subtract(throttles)
    return dict(size=size, marks=marks, cgroup=dict(delta), initial=initial, heads=heads, held=held,
                returned=returned, quiet=quiet, refusal_ns=refusal_ns)


@contextmanager
def session(size, folder, *options):
    args = ["taskset", "-c", "0,1", "dotnet", folder / "Credit.dll", str(base.PORT), str(size), *options]
    with base.port_lock(base.PORT), base.run.child(args) as proc:
        equal(base.run.line(proc), "ready", "listener")
        ids = base.identity(proc.pid)
        require(list(ids) == [proc.pid] and os.sched_getaffinity(proc.pid) == {0, 1}, "server placement")
        clock = base.process_clock(proc.pid)
        # Warm only the body-free path before the first observation.
        with connect(HEALTH) as health:
            finish(*health, 200)
        retained.drained(ids)
        command(proc, "sample")
        yield proc, ids, clock
        proc.stdin.close()
        require(proc.wait(timeout=35) == 0, "graceful stop failed")


def launch(size, encoding, diagnostic):
    with session(size, diagnostic or BIN) as (proc, ids, clock):
        waves = [wave(proc, ids, clock, size, encoding) for _ in range(WAVES)]
        result = {"waves": waves}
        if diagnostic:
            # Only the separate instrumented process gets a request for GC.
            result["lifetime"] = dict(command(proc, "lifetime"), pss=base.pss(ids))
        return result


def placement():
    require(os.sched_getaffinity(0) == {4} and os.getenv("DOTNET_PROCESSOR_COUNT") == "2", "CPU placement")
    require(not any(k.upper().startswith(("DOTNET_GC", "COMPLUS_", "DOTNET_EVENTPIPE", "LD_PRELOAD"))
                    for k in os.environ), "runtime overrides")


def capture(path, diagnostic):
    placement()
    pins = builds(diagnostic or BIN)
    with path.open("x") as out:
        print(json.dumps(pins), file=out, flush=True)
        for batch, size, encoding in schedule():
            quota()
            print(batch, size, encoding, flush=True)
            row = dict(batch=batch, size=size, encoding=encoding)
            try:
                row.update(launch(size, encoding, diagnostic))
                quota()
            except Exception as error:
                print(json.dumps(dict(row, failed=type(error).__name__)), file=out, flush=True)
                raise
            print(json.dumps(row, separators=(",", ":")), file=out, flush=True)
        require(builds(diagnostic or BIN) == pins, "build changed")


if __name__ == "__main__":
    os.umask(0o077)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--diagnostic", type=Path, help="separate build folder with lifetime counters")
    args = parser.parse_args()
    capture(args.path, args.diagnostic)
