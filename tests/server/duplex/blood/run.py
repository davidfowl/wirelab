"""Replay waiting clients against the native Blood duplex server over loopback."""
import argparse
from contextlib import contextmanager
from pathlib import Path
import select
import socket
import subprocess

from conformance.run import HOST, TIMEOUT, child, equal, line, read_exact
from tests.library.consumers import request
from tests.library.early_hints import NEXT, QUIET_SECONDS, check_date
from tests.server.upgrade.wire import GRANT, final

OFFER = b"Connection: TE\r\nTE: trailers\r\n"
COMPLETION = b"X-Complete: yes\r\n"
FIRST = b"1\r\na\r\n"
SECOND = b"1\r\nb\r\n"
TRAILER = b"0\r\nX-End: yes\r\n\r\n"
REUSABLE = ("ok", "held", "pair")


def closing_exchange(address, version):
    # RFC 9112 §6.1, #129. Both replies close. Only the HTTP/1.1 client
    # can decode chunks. Wait for a before sending b to exercise the flush.
    legacy = version == b"1.0"
    close = b"" if legacy else b"Connection: close\r\n"
    with socket.create_connection(address, TIMEOUT) as peer, peer.makefile("rb") as reader:
        peer.sendall(b"POST /duplex HTTP/" + version + b"\r\nHost: example.org\r\n"
                     b"Content-Length: 2\r\n" + close + b"\r\na")
        equal(line(reader), b"HTTP/1.1 200 OK", "status")
        check_date(reader)
        equal(line(reader), b"Connection: close", "closing reply")
        if not legacy:
            equal(line(reader), b"Transfer-Encoding: chunked", "framing")
        equal(line(reader), b"", "end of head")
        first = b"a" if legacy else FIRST
        equal(read_exact(reader, len(first)), first, "first write before remaining input")
        peer.sendall(b"b")
        last = b"b" if legacy else SECOND + b"0\r\n\r\n"
        equal(read_exact(reader, len(last)), last, "second write and terminator")
        equal(reader.read(1), b"", "closing EOF")


def exchange(peer, reader, mode, chunked, expect, offer, premature, queued):
    def receive(data, label):
        equal(read_exact(reader, len(data)), data, label)

    framing = b"Transfer-Encoding: chunked\r\nTrailer: X-End\r\n" if chunked else b"Content-Length: 2\r\n"
    fields = framing + (b"Expect: 100-continue\r\n" if expect else b"") + (OFFER if offer else b"")
    peer.sendall(request(b"POST", b"/duplex", fields))
    if expect:
        receive(GRANT, "grant before upload")
    rest = SECOND + TRAILER if chunked else b"b"
    # Queue even the successor in the early-return and mixed cases. Having bytes
    # available is different from the application finishing its read.
    peer.sendall((FIRST if chunked else b"a") + (rest + NEXT if queued else b""))
    if mode in ("mixed", "disabled"):
        peer.shutdown(socket.SHUT_WR)
        final(reader, 500)
        equal(reader.read(1), b"", "no hint or successor after rejection")
        return
    equal(line(reader), b"HTTP/1.1 200 OK", "status")
    check_date(reader)
    equal(line(reader), b"Transfer-Encoding: chunked", "framing")
    if offer:
        equal(line(reader), b"Trailer: X-Complete", "announcement")
    equal(line(reader), b"", "end of head")
    if mode != "fail-head":
        receive(FIRST, "first reply before remaining input")
    if mode == "held":
        peer.sendall(rest[:-1])
        equal(select.select([peer], [], [], QUIET_SECONDS)[0], [], "wait for trailer terminator")
        peer.sendall(rest[-1:] + NEXT)
    elif mode == "truncated":
        peer.sendall(rest[:-1])
    elif premature and chunked:
        # The altered build returns early. Give it the next size, still
        # withholding b. A data CRLF alone is skipped before a request
        # line (RFC 9112 §2.2), so EOF there no longer tests redispatch.
        peer.sendall(b"1\r\n")
    elif mode not in ("fail-head", "early", "timeout"):
        peer.sendall(rest + NEXT)
    if mode != "timeout":
        peer.shutdown(socket.SHUT_WR)

    if mode in REUSABLE or mode in ("fail-data", "fail-end"):
        receive(SECOND, "second reply")
    if mode in REUSABLE or mode == "fail-end" or premature:
        receive(b"0\r\n" + (COMPLETION if offer else b"") + b"\r\n", "terminal chunk and trailers")
    if mode in REUSABLE:
        final(reader, 204)
    if premature and chunked:
        # Only the altered server reads the size as a request line.
        final(reader, 400)
    # The original must never add another status after a committed failure.
    equal(reader.read(1), b"", "EOF")


@contextmanager
def listener(command):
    with child(command, 0, stdout=subprocess.PIPE, bufsize=0) as proc:
        if not select.select([proc.stdout], [], [], TIMEOUT)[0]:
            raise TimeoutError("waiting for Blood listener")
        yield proc, (HOST, int(proc.stdout.readline(16)))


def check_closing(host, mode, version):
    print(f"closing HTTP/{version.decode()} {mode}", flush=True)
    with listener([host, mode, "fixed", "plain"]) as (proc, address):
        closing_exchange(address, version)
        equal(proc.wait(timeout=TIMEOUT), 0, "host exit")
        # Flush the head, a, b and the final boundary. One exchange completed.
        equal(list(map(int, proc.stdout.read().split())), [4, 1, 0, 0, 0, 0], "flushes and outcomes")


def check(host, framing, mode, expect=True, offer=True, *, premature=False, queued=False):
    command = [host, mode, framing, "grant" if expect else "plain"]
    print(f"{framing} {mode} expect={expect} trailers={offer} queued={queued}", flush=True)
    with listener(command) as (proc, address):
        with socket.create_connection(address, TIMEOUT) as peer, peer.makefile("rb", buffering=0) as reader:
            exchange(peer, reader, mode, framing == "chunked", expect, offer, premature, queued)
        equal(proc.wait(timeout=TIMEOUT), 0, "host exit")
        # The hosted flush can fail after the bytes have reached TCP.
        # Even a failed final flush must stop a queued GET from dispatching.
        flushes = 5 if mode in REUSABLE else {"mixed": 1, "disabled": 1, "fail-head": 1, "fail-data": 3, "fail-end": 4}.get(mode, 2)
        expected = [flushes + expect, 2 if mode in REUSABLE else 0, int(mode == "truncated"),
                    int(mode in ("early", "refuse", "mixed", "disabled")), int(mode.startswith("fail-")), int(mode == "timeout")]
        if premature:
            # The altered build in mutation.py retires even though b never arrived.
            extra = int(framing == "chunked")
            expected = [3 + expect + extra, 1, extra, 0, 0, 0]
        equal(list(map(int, proc.stdout.read().split())), expected, "flushes and exchange outcomes")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("host", type=Path)
    host = parser.parse_args().host.resolve()
    for version in (b"1.0", b"1.1"):
        for mode in ("ok", "pair"):
            check_closing(host, mode, version)
    for framing in ("fixed", "chunked"):
        check(host, framing, "ok", expect=False, offer=False)
        check(host, framing, "early", queued=True)
        check(host, framing, "mixed", queued=True)
        check(host, framing, "disabled", queued=True)
        for mode in ("ok", "pair", "truncated", "early", "refuse", "fail-head", "fail-data", "fail-end", "timeout"):
            check(host, framing, mode)
    check(host, "chunked", "held")
