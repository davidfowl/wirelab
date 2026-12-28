"""Exercise the same behavior on the stock and trial comparison servers."""
from contextlib import ExitStack
from hashlib import sha256
from pathlib import Path
import socket
import sys

from bench.scale.store_projection.control import BODY, CASES, exchange, store
from comparison.boundary.run import (TIMEOUT, check_bodyless, check_empty_trailers,
                                     check_lengths, check_links, check_pipeline,
                                     check_replacement, read_head, receive, request, server)

PORT = 28738


def snapshots(port):
    # Observe both GET headers before the replacement. Each client must still
    # receive the old body, whether queued in the kernel or still being sent.
    target = b"/arbitrary?key=one"
    old = bytes(range(256)) * 4096
    new = b"replacement"

    def put(body, status):
        fields = b"Content-Length: %d\r\nConnection: close\r\n" % len(body)
        with socket.create_connection(("127.0.0.1", port), TIMEOUT) as peer, peer.makefile("rb") as f:
            peer.sendall(request(b"PUT", target, fields) + body)
            assert receive(f, status, b"") == []
            assert f.read(1) == b""

    put(old, 201)
    with ExitStack() as stack:
        clients = []
        for _ in range(2):
            peer = stack.enter_context(socket.create_connection(("127.0.0.1", port), TIMEOUT))
            f = stack.enter_context(peer.makefile("rb"))
            peer.sendall(request(b"GET", target))
            head = read_head(f, 200)
            assert head.get_all("Content-Length") == [str(len(old))]
            assert "Transfer-Encoding" not in head
            clients.append((peer, f))
        put(new, 204)
        for peer, f in clients:
            assert f.read(len(old)) == old
            peer.sendall(request(b"GET", b"/arbitrary?key=two") +
                         request(b"GET", target, b"Connection: close\r\n"))
            assert receive(f, 404, b"") == []
            assert receive(f, 200, new) == []
            assert f.read(1) == b""


def check(binary):
    print(sha256(binary.read_bytes()).hexdigest(), flush=True)
    with server([str(binary), str(PORT), "1024"], PORT):
        for test in (check_pipeline, check_replacement, check_bodyless, check_empty_trailers,
                     check_lengths, check_links):
            test("C#", PORT)
        snapshots(PORT)
        store(PORT, BODY)
        for method in (b"GET", b"HEAD"):
            for i, fields in enumerate(CASES):
                exchange(PORT, method, fields, 304 if i in (1, 2, 6) else 200)
            for fields in CASES[:2]:
                exchange(PORT, method, fields, 404, b"/absent")
            exchange(PORT, method, b'If-None-Match: "one"\r\nIf-None-Match: "two"\r\n', 200)
    print("Stored payload snapshots and conditional requests passed", flush=True)


if __name__ == "__main__":
    if not __debug__ or len(sys.argv) != 3:
        sys.exit("Enable assertions and pass the stock and candidate Native AOT executables.")
    a, b = (Path(name).resolve() for name in sys.argv[1:])
    if a.read_bytes() == b.read_bytes():
        sys.exit("Expected two different builds.")
    for exe in (a, b):
        check(exe)
