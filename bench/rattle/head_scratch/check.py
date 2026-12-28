"""Loopback correctness only. One worker, two serial connections, no rate input."""
import argparse
from email.utils import formatdate
from hashlib import sha256
import json
import os
from pathlib import Path
import socket
import tempfile
from time import time_ns

from tests.interop import server
from tests.library.consumers import request

PINS = {
    "scratch": "8c70a195cacdfeba571bc87524cd04474c578542c09a244568eecb7fbed2a6e9",
    "marks": "b1cbbd3c79539ace48f1ee0cc4080439f002260dbe146a78dd8879f70d0f0f4c",
}
SECOND = 10**9
LINKS = (b'X-Label:   red:blue  \r\nLink: </a>; rel=first; title="a,b"\r\n'
         b'Link: </b>; rel=last; title="c:d"\r\n')
CLOSE = b"Connection: close\r\n"
CHUNK = b"X-Note: start\r\nTransfer-Encoding: chunked\r\nTrailer: X-Note\r\n"
END = b"3\r\nabc\r\n0\r\nX-Note: end\r\n\r\n"


def require(ok, name):
    if not ok:
        raise ValueError(name)


def get(path, status, payload=b"", fields=b"", head=False, close=False):
    cmd = request(b"HEAD" if head else b"GET", path, CLOSE if close else b"")
    suffix = fields + (CLOSE if close else b"") + b"Content-Length: %d\r\n\r\n" % len(payload)
    return cmd, status, suffix + (b"" if head else payload)


def connections(marked):
    plain = get(b"/missing", 404)
    links = get(b"/control/links", 200, b"abc", LINKS)
    last = get(b"/missing", 404, close=True)
    first = [[plain], [links, plain], [get(b"/control/links", 200, b"abc", LINKS, head=True)], [last]]
    trailer = request(b"GET", b"/control/tails/body", b"Connection: TE\r\nTE: trailers\r\n")
    second = [[plain], [(trailer, 200, CHUNK + b"\r\n" + END)]]
    if marked:
        second += [[get(b"/diagnostic/wide", 200, b"abc", b"X-Length: " + b"x"*1024 + b"\r\n")],
                   [plain], [get(b"/diagnostic/partial", 202, b"xyz")]]
    second += [[links], [last]]
    return first, second


def expected(status, suffix, second):
    return (b"HTTP/1.1 %d " % status + (b"OK" if status == 200 else b"")
            + b"\r\nDate: " + formatdate(second, usegmt=True).encode() + b"\r\n" + suffix)


def verify(folder):
    for name, pin in PINS.items():
        binary = (folder/name).read_bytes()
        require(sha256(binary).hexdigest() == pin, "binary")
        require(binary == (folder/(name+".verdict")).read_bytes(), "verdict")


def live(binary, row, trace):
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    with server([str(binary), str(port), "1", "512"], port, stderr=trace) as proc:
        for groups in connections(row["arm"] == "marks"):
            with socket.create_connection(("127.0.0.1", port), timeout=4) as peer, peer.makefile("rb") as reader:
                for group in groups:
                    before = time_ns()
                    peer.sendall(b"".join(cmd for cmd, _, _ in group))
                    for _, status, suffix in group:
                        data = reader.read(len(expected(status, suffix, 0)))
                        row["responses"].append([before, time_ns(), data.decode("ascii")])
                row["eof"].append(reader.read(1) == b"")
        require(proc.poll() is None, "early exit")


def capture(path, folder):
    require(__debug__ and os.sched_getaffinity(0) == set(range(4)), "cores")
    verify(folder)
    with path.open("x") as out:
        for arm, pin in PINS.items():
            row = dict(arm=arm, sha256=pin, responses=[], eof=[])
            with tempfile.TemporaryFile() as trace:
                try:
                    live(folder/arm, row, trace)
                except (AssertionError, OSError, RuntimeError, ValueError) as error:
                    row["failure"] = repr(error)
                trace.seek(0)
                row["events"] = trace.read().decode("ascii", errors="replace").splitlines()
            print(json.dumps(row), file=out, flush=True)
    verify(folder)


def replay(lines):
    for line, (arm, pin) in zip(lines, PINS.items(), strict=True):
        row = json.loads(line)
        require((row["arm"], row["sha256"]) == (arm, pin), "pin")
        require("failure" not in row, row.get("failure", "failure"))
        require(row["eof"] == [True, True], "EOF")
        marked = arm == "marks"
        cases = [case for groups in connections(marked) for group in groups for case in group]
        events = iter(row["events"])
        saved = 0
        for (_, status, suffix), (start, stop, wire) in zip(cases, row["responses"], strict=True):
            require(0 < start <= stop <= start + 4*SECOND, "clock interval")
            require(any(wire.encode("ascii") == expected(status, suffix, second)
                        for second in range(start//SECOND, stop//SECOND+1)), "wire")
            if not marked:
                continue
            require(next(events, None) == f"begin {status} {saved} 0", "take")
            head = wire.index("\r\n\r\n") + 4
            if status == 202:
                require(next(events, None) == f"park 13 {head}", "park")
                require(next(events, None) == f"resume 13 {head}", "resume")
            action, *values = next(events, "missing").split()
            require(action in ("discard", "save") and values, "finish")
            cap = int(values[0])
            require(cap >= max(head, saved), "space")
            if head > 512:
                require(action == "discard" and len(values) == 1, "oversize")
                saved = 0
            else:
                require(action == "save" and cap <= 512 and values[1:] == ["0"], "retain")
                saved = cap
        require(next(events, None) is None, "extra marks")
        print(arm, len(cases), "replies", len(row["events"]), "marks")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--capture", type=Path)
    args = parser.parse_args()
    if args.capture:
        capture(args.path, args.capture.resolve())
    with args.path.open() as src:
        replay(src)
