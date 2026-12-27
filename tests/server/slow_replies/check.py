"""Order slow replies through a single worker and verify each interrupted peer."""
import argparse
from contextlib import ExitStack
import hashlib
import json
from pathlib import Path
import socket
import time

from tests.interop import server
from tests.library.slow_replies import LARGE, SMALL, connect, exchange, request

LIMIT = 128 << 20
SHORT = LARGE[:4 << 20]
CASES = [(count, 0) for count in (21, 22, 23)] + [(22, 3), (23, 3)]
PORTS = {"blood": 18118, "rattle": 18117}


def head(reader, expected):
    status = reader.readline()
    assert status.startswith(b"HTTP/1.1 200 "), status
    lengths = []
    total = len(status)
    while (line := reader.readline()) != b"\r\n":
        assert line.endswith(b"\r\n") and b":" in line, line
        total += len(line)
        name, value = line.split(b":", 1)
        assert name.lower() != b"transfer-encoding"
        if name.lower() == b"content-length":
            lengths.append(value.strip())
    assert lengths == [str(expected).encode()], lengths
    assert 0 < total + 2 <= 4096, "unexpected store envelope"
    return total + 2


def queue(peer):
    """Linux diagnostic, before reading any payload from the connection."""
    local = "0100007F:%04X" % peer.getpeername()[1]
    remote = "0100007F:%04X" % peer.getsockname()[1]
    for line in Path("/proc/self/net/tcp").read_text().splitlines()[1:]:
        fields = line.split()
        if fields[1:4] == [local, remote, "01"]:
            return int(fields[4].split(":")[0], 16)
    raise AssertionError("expected the active server socket")


def probe(port):
    with connect(port) as client:
        start = time.monotonic_ns()
        exchange(client, b"GET", b"/small", 200, SMALL)
    delay = time.monotonic_ns() - start
    assert delay < 10**9, f"fresh GET needed {delay} ns"
    return delay


def drain(reader, data):
    received = 0
    while received < len(data):
        try:
            block = reader.read1(min(65536, len(data) - received))
        except ConnectionResetError:
            return received, "reset"
        if not block:
            return received, "eof"
        assert block == data[received:received + len(block)], f"wrong payload at {received}"
        received += len(block)
    head(reader, len(SMALL))
    assert reader.read(len(SMALL)) == SMALL
    assert reader.read(1) == b"", "bytes after pipelined response"
    return received, "complete"


def boundary(extra):
    assert extra in (0, 1)
    return (LARGE + LARGE)[:(8 << 20) - 21 * 81 + extra]


def observe(port, count, short, extra=None):
    bodies = [SHORT] * short + [LARGE] * (count - short)
    if extra is not None:
        bodies[-1] = boundary(extra)
    with connect(port) as writer:
        exchange(writer, b"PUT", b"/large", LARGE, 201, b"")
        exchange(writer, b"PUT", b"/small", SMALL, 201, b"")
        if short:
            exchange(writer, b"PUT", b"/short", SHORT, 201, b"")
        if extra is not None:
            exchange(writer, b"PUT", b"/last", bodies[-1], 201, b"")
    successor = request(b"GET", b"/small", more=b"Connection: close\r\n")
    with ExitStack() as stack:
        start = time.monotonic_ns()
        readers, peers = [], []
        for i, data in enumerate(bodies):
            peer = stack.enter_context(connect(port, 4096))
            reader = stack.enter_context(peer.makefile("rb", buffering=8192))
            readers.append(reader)
            path = b"/short" if i < short else b"/large"
            if extra is not None and i == count - 1:
                path = b"/last"
            peer.sendall(request(b"GET", path) + successor)
            envelope = head(reader, len(data))
            # Only one worker. It has to move off the big reply to answer this one.
            delay = probe(port)
            window = peer.getsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF)
            pending = queue(peer)
            assert 0 < pending and pending + window + 8192 < len(data), (pending, window)
            peers.append(dict(size=len(data), envelope=envelope, probe_ns=delay, tx=pending, window=window))
            time.sleep(.003)  # avoid equal deadlines on millisecond clocks
        for reader, record, body in zip(readers, peers, bodies, strict=True):
            record["bytes"], record["end"] = drain(reader, body)
        final = probe(port)
        row = dict(count=count, short=short, peers=peers, final_ns=final, elapsed_ns=time.monotonic_ns() - start)
        if extra is not None:
            row["extra"] = extra
        return row


def check(row):
    count = row["count"]
    assert len(row["peers"]) == count
    assert 0 < row["elapsed_ns"] < 30 * 10**9, "write deadline may have expired"
    assert 0 < row["final_ns"] < 10**9
    assert (count, row["short"]) in CASES
    if "extra" in row:
        assert (count, row["short"]) == (21, 0)
    victims = []
    for index, record in enumerate(row["peers"], 1):
        size = len(SHORT if index <= row["short"] else LARGE)
        if "extra" in row and index == count:
            size = len(boundary(row["extra"]))
        assert record["size"] == size and record["window"] > 0
        assert 0 < record["envelope"] <= 4096
        assert 0 < record["probe_ns"] < 10**9
        assert 0 < record["tx"] and record["tx"] + record["window"] + 8192 < size
        if record["end"] == "complete":
            assert record["bytes"] == size
        else:
            assert record["end"] in ("eof", "reset") and 0 < record["bytes"] < size
            victims.append(index)
    charges = [p["size"] + p["envelope"] for p in row["peers"]]
    held = sum(charges)
    if "extra" in row:
        assert held == LIMIT + row["extra"], "expected exact store envelope total"
    expected = []
    while held > LIMIT:
        held -= charges[len(expected)]
        expected.append(len(expected) + 1)
    assert victims == expected, f"{count} peers, interrupted {victims}, expected {expected}"


def capture(name, path, port, edge=False):
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    for args in ([(21, 0, 0), (21, 0, 1)] if edge else CASES):
        with server([str(path.resolve()), str(port), "1"], port):
            row = observe(port, *args)
        assert hashlib.sha256(path.read_bytes()).hexdigest() == digest
        yield dict(server=name, binary=digest, **row)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("run without -O")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name", choices=PORTS)
    parser.add_argument("store", type=Path)
    parser.add_argument("--port", type=int)
    parser.add_argument("--edge", action="store_true")
    args = parser.parse_args()
    rows = []
    for result in capture(args.name, args.store, args.port or PORTS[args.name], args.edge):
        print(json.dumps(result, separators=(",", ":")), flush=True)
        rows.append(result)
    for result in rows:
        check(result)
