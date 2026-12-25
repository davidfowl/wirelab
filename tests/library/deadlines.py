"""Check absolute phase deadlines over real sockets in the standalone applications."""
from concurrent.futures import ThreadPoolExecutor
import socket
import sys
import time

from tests.interop import server
from tests.library.consumers import EXAMPLES, HELLO, request, response

HEADER_SECONDS = 10
BODY_SECONDS = 30
CONNECT_SECONDS = 5


def expect_expiry(peer, reader, start, budget, progress):
    # The second write is well inside the phase. An idle timer would grant
    # another full budget here and miss the upper bound by several seconds.
    time.sleep(budget * 0.6)
    peer.sendall(progress)
    peer.settimeout(budget)
    first = reader.read(1)
    elapsed = time.monotonic() - start
    assert first == b"", ("expected silent timeout", first)
    assert budget - 0.5 <= elapsed < budget * 1.35, (elapsed, budget)
    return round(elapsed, 2)


def check(language):
    cmd, port = EXAMPLES[language]
    address = ("127.0.0.1", port)
    with server(cmd + [str(port)], port):
        with socket.create_connection(address, CONNECT_SECONDS) as peer, peer.makefile("rb") as reader:
            # A client that got its reply and then says nothing keeps the
            # connection only until the next head deadline (CVE-2019-5739).
            peer.sendall(request(b"GET", b"/"))
            response(reader, 200, HELLO)
            start = time.monotonic()
            peer.settimeout(HEADER_SECONDS * 2)
            assert reader.read(1) == b"", "expected a silent close of the idle connection"
            idle = round(time.monotonic() - start, 2)
            assert HEADER_SECONDS - 0.5 <= idle < HEADER_SECONDS * 1.35, f"{language}: idle connection closed after {idle} s"

        with socket.create_connection(address, CONNECT_SECONDS) as peer, peer.makefile("rb") as reader:
            # Spend part of the first budget, then complete the request. The
            # successor must receive a fresh budget, shared by all its fields.
            peer.sendall(b"GET / ")
            time.sleep(HEADER_SECONDS * 0.25)
            peer.sendall(b"HTTP/1.1\r\nHost: example.org\r\n\r\n")
            response(reader, 200, HELLO)
            start = time.monotonic()
            peer.sendall(b"GET / HTTP/1.1\r\nHost: ex")
            head = expect_expiry(peer, reader, start, HEADER_SECONDS, b"ample.org\r\nX-Note: a")

        with socket.create_connection(address, CONNECT_SECONDS) as peer, peer.makefile("rb") as reader:
            peer.sendall(request(b"POST", b"/echo", b"Transfer-Encoding: chunked\r\nExpect: 100-continue\r\n"))
            assert reader.readline().startswith(b"HTTP/1.1 100 ")
            assert reader.readline() == b"\r\n"
            start = time.monotonic()
            peer.sendall(b"1\r\na")
            body = expect_expiry(peer, reader, start, BODY_SECONDS, b"\r\n0\r\nX-Note: a")

        with socket.create_connection(address, CONNECT_SECONDS) as peer, peer.makefile("rb") as reader:
            peer.sendall(request(b"GET", b"/", b"Connection: close\r\n"))
            response(reader, 200, HELLO)
            assert reader.read() == b""
    print(language, "idle after a reply", idle, "s, second head", head, "s, chunk through incomplete trailers", body,
          "s, fresh connection served", flush=True)


if __name__ == "__main__":
    with ThreadPoolExecutor(max_workers=len(EXAMPLES)) as pool:
        list(pool.map(check, sys.argv[1:] or EXAMPLES))
