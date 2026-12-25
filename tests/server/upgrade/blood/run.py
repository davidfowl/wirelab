"""Run with python -m tests.server.upgrade.blood.run tests/server/upgrade/blood/upgrade."""
import argparse
from pathlib import Path
import select
import socket
import subprocess

from conformance.run import HOST, TIMEOUT, child, equal, line, read_exact
from tests.library.consumers import request
from tests.library.early_hints import NEXT, QUIET_SECONDS, check_date

OFFER = b"Connection: Upgrade\r\nUpgrade: ChAt/Ab\r\n"
GRANT = b"HTTP/1.1 100 Continue\r\n\r\n"
SWITCH = b"HTTP/1.1 101 Switching Protocols\r\nConnection: Upgrade\r\nUpgrade: chat/Ab\r\n\r\n"
OPAQUE = NEXT + b"\x00\xff"
FIRST = b"1\r\na\r\n"
CHUNKS = FIRST + b"2\r\nbc\r\n0\r\nX-End: yes\r\n\r\n"


def final(reader, status):
    equal(line(reader), b"HTTP/1.1 %d " % status, "HTTP response")
    check_date(reader)
    if status != 403:
        equal(line(reader), b"Connection: close", "closing")
    if status != 204:
        equal(line(reader), b"Content-Length: 0", "empty body")
    equal(line(reader), b"", "end of fields")


def hold_trailer(peer, reader, control):
    peer.sendall(FIRST)
    if control is not None:
        # Require streaming progress before the second chunk becomes available.
        if not select.select([control], [], [], TIMEOUT)[0]:
            raise TimeoutError("waiting for first decoded byte")
        equal(control.readline(16), b"first\n", "first byte before drain")
    # A complete trailer field without the final blank line cannot transfer ownership.
    peer.sendall(CHUNKS[len(FIRST):-2])
    equal(select.select([peer], [], [], QUIET_SECONDS)[0], [], "waiting for the trailer terminator")
    peer.sendall(b"\r\n")
    equal(read_exact(reader, len(SWITCH)), SWITCH, "switch before first opaque byte")
    peer.sendall(OPAQUE)


def exchange(peer, reader, mode, chunked, expect, grant, status, prefix=b"", control=None):
    if chunked:
        framing, data = b"Transfer-Encoding: chunked\r\nTrailer: X-End\r\n", CHUNKS
    elif mode == "zero":
        framing, data = b"Content-Length: 0\r\n", b""
    else:
        framing, data = b"Content-Length: 3\r\n", b"abc"
    fields = OFFER + framing + (b"Expect: 100-continue\r\n" if expect else b"")
    method = b"post" if mode == "lowercase" else b"POST"
    head = request(method, b"/upgrade", fields)
    if expect:
        peer.sendall(head)
        head = b""
    if grant:
        equal(read_exact(reader, len(GRANT)), GRANT, "grant before body")
    if mode == "held":
        hold_trailer(peer, reader, control)
    elif mode != "fail-grant" and not (mode == "quota" and not chunked):
        if mode == "truncated":
            data = data[:-1]
        # A GET queued behind the upload becomes opaque after a switch, remains
        # HTTP after a decline and must never be dispatched on a closing error.
        suffix = b"" if mode == "truncated" else NEXT
        if status == 101:
            suffix = OPAQUE
        peer.sendall(head + data + suffix)
    peer.shutdown(socket.SHUT_WR)
    if status == 101:
        if mode != "held":
            equal(read_exact(reader, len(SWITCH)), SWITCH, "switch")
        if mode != "fail-switch":
            equal(read_exact(reader, len(prefix + OPAQUE)), prefix + OPAQUE, "exact opaque suffix")
    elif status is not None:
        final(reader, status)
        if status == 403:
            final(reader, 204)
    equal(reader.read(1), b"", "EOF without another response")


def check(host, handler, framing, mode, status, expect=True, prefix=b""):
    chunked = framing == "chunked"
    grant = expect and mode != "zero" and not (mode == "quota" and not chunked)
    command = [host, handler, mode, "grant" if grant else "plain", framing]
    print(f"{handler} {framing} {mode} expect={expect}", flush=True)
    with child(command, 0, stdout=subprocess.PIPE, bufsize=0) as proc:
        if not select.select([proc.stdout], [], [], TIMEOUT)[0]:
            raise TimeoutError("waiting for Blood listener")
        port = int(proc.stdout.readline(16))
        with socket.create_connection((HOST, port), TIMEOUT) as peer, peer.makefile("rb", buffering=0) as reader:
            control = proc.stdout if handler == "stream" else None
            exchange(peer, reader, mode, chunked, expect, grant, status, prefix, control)
        equal(proc.wait(timeout=TIMEOUT), 0, "Blood host exit")
        broken = mode in ("fail-grant", "fail-switch")
        owner = status == 101 and not broken
        flushes = grant + (status is not None) + owner + (status == 403)
        completed = 2 if status == 403 else int(owner)
        expected = [int(owner), flushes, completed, int(status in (400, 413)), int(status == 500), int(broken)]
        equal(list(map(int, proc.stdout.read().split())), expected, "owners, flushes and outcomes")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("host", type=Path)
    host = parser.parse_args().host.resolve()
    subprocess.run([host, "options"], check=True, timeout=TIMEOUT)
    for handler in ("buffer", "stream"):
        for framing in ("fixed", "chunked"):
            check(host, handler, framing, "accept", 101, expect=False)
            check(host, handler, framing, "accept", 101)
            check(host, handler, framing, "decline", 403)
            check(host, handler, framing, "quota", 413)
            check(host, handler, framing, "truncated", 400)
        check(host, handler, "fixed", "zero", 500)
        for policy in ("default", "method-only", "body-only", "lowercase"):
            check(host, handler, "fixed", policy, 403)
        check(host, handler, "fixed", "fail-grant", None)
        check(host, handler, "chunked", "fail-switch", 101)
        check(host, handler, "chunked", "held", 101)
    check(host, "stream", "fixed", "partial", 500)
    check(host, "stream", "fixed", "last", 101)
    check(host, "stream", "chunked", "last", 500)
