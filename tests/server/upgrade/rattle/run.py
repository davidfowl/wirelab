"""Exercise the native Rattle Upgrade handler with a real waiting peer."""
import argparse
from pathlib import Path
import select
import socket
import subprocess

from conformance.run import HOST, TIMEOUT, child, equal, read_exact
from tests.library.consumers import request
from tests.library.early_hints import NEXT
from tests.server.upgrade.wire import CHUNKS, GRANT, OFFER, OPAQUE, SWITCH, final, hold_trailer

REASONS = {400: b"Bad Request", 413: b"Content Too Large", 500: b"Internal Server Error"}


def exchange(peer, reader, case, status):
    path = {"decline": b"/decline", "partial": b"/partial"}.get(case, b"/upgrade")
    fixed = case in ("fixed", "partial")
    framing = b"Content-Length: 3\r\n" if fixed else b"Transfer-Encoding: chunked\r\nTrailer: X-End\r\n"
    peer.sendall(request(b"POST", path, OFFER + framing + b"Expect: 100-continue\r\n"))
    equal(read_exact(reader, len(GRANT)), GRANT, "grant before upload")
    if case == "held":
        hold_trailer(peer, reader, None)
    else:
        # A separate read after 100, with the post-switch bytes already queued.
        data = {"fixed": b"abc", "partial": b"abc", "truncated": CHUNKS[:-1],
                "quota": b"4\r\n", "decline": CHUNKS, "chunked": CHUNKS}[case]
        suffix = OPAQUE if status == 101 else NEXT if status == 403 else b""
        peer.sendall(data + suffix)
    peer.shutdown(socket.SHUT_WR)
    if status == 101:
        if case != "held":
            equal(read_exact(reader, len(SWITCH)), SWITCH, "switch")
        equal(read_exact(reader, len(OPAQUE)), OPAQUE, "owner's exact input")
    else:
        final(reader, status, REASONS.get(status, b""))
        if status == 403:
            final(reader, 204)
    equal(reader.read(1), b"", "EOF")


def check(host, handler, case, status):
    with child([host, "--upload-upgrade-tcp", handler], 0, stdout=subprocess.PIPE, bufsize=0) as proc:
        if not select.select([proc.stdout], [], [], TIMEOUT)[0]:
            raise TimeoutError("waiting for native Rattle listener")
        port = int(proc.stdout.readline(16))
        with socket.create_connection((HOST, port), TIMEOUT) as peer, peer.makefile("rb", buffering=0) as reader:
            exchange(peer, reader, case, status)
        equal(proc.wait(timeout=TIMEOUT), 0, "Rattle exit")
        print(handler, case, status)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("host", type=Path)
    binary = parser.parse_args().host.resolve()
    equal(binary.read_bytes() == binary.with_suffix(".verdict").read_bytes(), True, "native verdict")
    for kind in ("buffer", "stream"):
        for name, code in (("fixed", 101), ("chunked", 101), ("held", 101),
                           ("truncated", 400), ("quota", 413), ("decline", 403)):
            check(binary, kind, name, code)
    check(binary, "stream", "partial", 500)
