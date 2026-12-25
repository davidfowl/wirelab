"""Run with python -m tests.server.hints.run /path/to/blood-hints."""
import argparse
from pathlib import Path
import select
import socket
import subprocess

from conformance.run import HOST, TIMEOUT, child, equal, line, read_exact
from tests.library.consumers import request
from tests.library.early_hints import HINTS, NEXT, check_date, exchange


def expected_hints(mode, hints):
    if mode == "count":
        return [[f"</{i}>".encode() for i in range(100)]]
    if mode == "section":
        rows = [b"x" * (8192 - len(b"Link: "))] * 7
        overhead = len(b"HTTP/1.1 103 Early Hints\r\n\r\n") + 8 * len(b"Link: \r\n")
        return [rows + [b"x" * (65536 - overhead - sum(map(len, rows)))]]
    return [[link] for link, _ in HINTS[:hints]]


def refusal(peer, reader, method, hints, mode):
    if method == b"POST":
        peer.sendall(request(method, b"/hints", b"Content-Length: 3\r\nExpect: 100-continue\r\n"))
        equal(line(reader), b"HTTP/1.1 100 Continue", "grant")
        equal(line(reader), b"", "end of grant")
        peer.sendall(b"abc" + NEXT)
    else:
        peer.sendall(request(method, b"/hints") + NEXT)

    for links in expected_hints(mode, hints):
        equal(line(reader), b"HTTP/1.1 103 Early Hints", "hint")
        for link in links:
            equal(line(reader), b"Link: " + link, "provisional field")
        equal(line(reader), b"", "end of hint")

    # A failed flush leaves an uncertain boundary despite the complete
    # bytes seen here. Only a clean boundary permits the closing 500.
    if mode != "flush":
        equal(line(reader), b"HTTP/1.1 500 ", "final failure")
        check_date(reader)
        equal(line(reader), b"Connection: close", "close")
        equal(line(reader), b"Content-Length: 0", "empty body")
        equal(line(reader), b"", "end of failure")
    equal(reader.read(1), b"", "no successor")


def legacy(peer, reader, method, limit):
    # RFC 9110 §15.2 forbids 1xx for HTTP/1.0. The application still
    # needs both callbacks to reach its final response (#110).
    upload = method == b"POST"
    fields = b"Content-Length: 3\r\nExpect: 100-continue\r\n" if upload else b""
    peer.sendall(method + b" /hints HTTP/1.0\r\n" + fields + b"\r\n" + (b"abc" if upload else b"") + NEXT)
    exhausted = limit == 1
    equal(line(reader), b"HTTP/1.1 500 " if exhausted else b"HTTP/1.1 200 OK", "HTTP/1.0 first status")
    check_date(reader)
    equal(line(reader), b"Connection: close", "legacy close")
    equal(line(reader), b"Content-Length: 0" if exhausted else b"Content-Length: 5", "legacy length")
    equal(line(reader), b"", "end of final response head")
    if not exhausted and method != b"HEAD":
        equal(read_exact(reader, 5), b"hello", "final body")
    equal(reader.read(1), b"", "no successor")


def check(host, mode, method, limit, hints):
    with child([host, mode, str(limit)], 0, stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0) as proc, proc.stdin:
        if not select.select([proc.stdout], [], [], TIMEOUT)[0]:
            raise TimeoutError("waiting for Blood listener")
        port = int(proc.stdout.readline(16))
        ok, broken = mode == "normal", mode == "flush"
        with socket.create_connection((HOST, port), TIMEOUT) as peer, peer.makefile("rb", buffering=0) as reader:
            if mode == "legacy":
                legacy(peer, reader, method, limit)
            elif ok:
                exchange(peer, reader, proc.stdin, method)
            else:
                refusal(peer, reader, method, hints, mode)
        equal(proc.wait(timeout=TIMEOUT), 0, "Blood host exit")
        if mode == "legacy":
            # Only the final response may flush. Suppressed hints still
            # spend a slot, so exhaustion ends after one continuation.
            expected = [hints, 1, int(limit == 2), int(limit == 1), 0]
        else:
            flushes = (method == b"POST") + hints + (2 if ok else int(not broken))
            expected = [hints - int(broken), flushes, 2 if ok else 0, int(not ok and not broken), int(broken)]
        equal(list(map(int, proc.stdout.read().split())), expected, "callbacks, flushes and outcomes")
    print(f"{method.decode()} {mode} (max_interim={limit}) passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("host", type=Path)
    host = parser.parse_args().host.resolve()
    subprocess.run([host, "options", "0"], check=True, timeout=TIMEOUT)
    for verb in (b"GET", b"HEAD", b"POST"):
        check(host, "normal", verb, 3 if verb == b"POST" else 2, 2)
    for fault in ("invalid", "blank", "framing", "body", "plain", "extra", "overflow", "wide"):
        check(host, fault, b"GET", 2, 0)
    for fault in ("callback", "flush", "count", "section"):
        check(host, fault, b"GET", 2, 1)
    # A 100 consumes one slot even though the handler only counts 103s.
    check(host, "limit", b"POST", 1, 0)
    check(host, "limit", b"POST", 2, 1)
    for verb in (b"GET", b"HEAD", b"POST"):
        check(host, "legacy", verb, 2, 2)
    check(host, "legacy", b"GET", 1, 1)
