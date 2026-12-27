"""Single-worker socket spans on ordinary requests, no clock instrumentation."""
import argparse
from contextlib import ExitStack
import json
from pathlib import Path
import re
import socket
import subprocess
from tempfile import TemporaryDirectory

from bench.soak import run
from conformance.run import child, equal, HOST, reply, TIMEOUT
from ..last_growth import sizes
from ..report import require
from ..room.eight.refund.parked import capture as credit

HERE = Path(__file__).parent
ARMS = {"eight": 8192, "four": 4096}
LINES = (4095, 4096, 4097, 8191, 8192)
BODIES = (0, 1, *LINES, 8193, 16383, 16384, 16385, 65536, 258049, sizes.LIMIT)


def plan():
    for kind in ("line", "field", "fixed", "chunk", "many"):
        for n in LINES if kind in ("line", "field") else BODIES:
            yield kind, n


def pair(kind, n, sums):
    """Return request + credit successor, expected body, and first payload offset."""
    if kind == "line":
        line = b"GET /echo? HTTP/1.1"
        query = b"?" + b"a" * (n - len(line))
        target = b"GET /echo" + query + b" HTTP/1.1"
        equal(len(target), n, "line length")
        return target + b"\r\nHost: a\r\n\r\n" + credit.FREE, query, 0
    if kind == "field":
        marker = b"?field-%d" % n
        field = b"X-Note: " + b"x" * (n - 8)
        equal(len(field), n, "field length")
        wire = b"GET /echo" + marker + b" HTTP/1.1\r\nHost: a\r\n" + field + b"\r\n\r\n"
        return wire + credit.FREE, marker, 0
    payload = sizes.DATA[:n]
    wanted = b"%d %d" % (n, sums[n])
    head = b"POST /sum HTTP/1.1\r\nHost: a\r\n"
    if kind == "fixed":
        head += b"Content-Length: %d\r\n\r\n" % n
        return head + payload + credit.FREE, wanted, len(head)
    head += b"Transfer-Encoding: chunked\r\n\r\n"
    step = 4096 if kind == "many" else max(n, 1)
    chunks = (payload[i:i+step] for i in range(0, n, step))
    framed = b"".join(b"%x\r\n%s\r\n" % (len(part), part) for part in chunks)
    return head + framed + b"0\r\n\r\n" + credit.FREE, wanted, len(head) + len(b"%x\r\n" % n)


def exchanges():
    sums = {n: run.checksum(sizes.DATA[:n]) for n in BODIES}
    return [(kind, n, *pair(kind, n, sums)) for kind, n in plan()]


def listener(app, cases, folder):
    with socket.socket() as sock:
        sock.bind((HOST, 0))
        port = sock.getsockname()[1]
    cmd = ["strace", "--kill-on-exit", "-ff", "-qq", "-s", "0", "-yy", "-o", str(folder / "calls"),
           "-e", "trace=read,readv,recvfrom,recvmsg", str(app.resolve()), str(port), "1", str(sizes.LIMIT)]
    with child(cmd, port, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc, proc.stdin:
        # One worker. Separate connections keep each group below the cap of 100.
        for group in dict.fromkeys(kind for kind, _ in plan()):
            with ExitStack() as stack:
                sock, reader = credit.connect(stack, port, proc)
                for kind, _, wire, expected, _ in cases:
                    if kind == group:
                        sock.sendall(wire)
                        reply(reader, {"status": 200, "length": len(expected)}, expected)
                        free = str(sizes.LIMIT).encode()
                        reply(reader, {"status": 200, "length": len(free)}, free)
                sock.shutdown(socket.SHUT_WR)
                equal(reader.read(1), b"", "EOF after last pair")
        proc.stdin.close()
        equal(proc.wait(timeout=TIMEOUT), 0, "listener exit")
        equal(proc.stdout.read(), b"stopped\n", "drained")


def spans(folder):
    # Only TCP counts for the single worker. Discard descriptors, endpoint
    # names and sockets' zero-byte EOF reads during teardown.
    workers = 0
    for path in folder.glob("calls.*"):
        worker = False
        for line in path.read_text().splitlines():
            if "<TCP:" not in line:
                continue
            m = re.fullmatch(r'read\(\d+<TCP:.*>, ""(?:\.\.\.)?, (\d+)\)\s+= (\d+)', line)
            require(m is not None, "unexpected TCP trace")
            offered, received = map(int, m.groups())
            if received:
                worker = True
                yield offered, received
        workers += int(worker)
    require(workers == 1, "expected one TCP worker")


def assign(calls, cases):
    # The client waits for both replies before sending the next pair.
    stream = iter(calls)
    for kind, n, wire, _, _ in cases:
        at = 0
        reads = []
        while at < len(wire):
            offer, got = next(stream)
            require(0 < got <= offer, "invalid read")
            reads.append([offer, got])
            at += got
        equal(at, len(wire), "pair boundary")
        yield [kind, n, reads]
    require(next(stream, None) is None, "unassigned read")


def capture(folder, apps):
    folder.mkdir()
    cases = exchanges()
    for arm, app in zip(ARMS, apps, strict=True):
        digest, = credit.pins("Rattle", app)
        with TemporaryDirectory() as tmp:
            listener(app, cases, Path(tmp))
            rows = list(assign(spans(Path(tmp)), cases))
        equal(credit.pins("Rattle", app), [digest], "changed adapter")
        with (folder / f"{arm}.jsonl").open("x") as stream:
            print(json.dumps({"sha256": digest, "buffer": ARMS[arm]}), file=stream)
            for row in rows:
                print(json.dumps(row, separators=(",", ":")), file=stream)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("eight", type=Path)
    parser.add_argument("four", type=Path)
    args = parser.parse_args()
    capture(args.folder, (args.eight, args.four))
