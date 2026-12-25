"""Public listener admission by socket peer, independent of HTTP fields (#112)."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from http.client import parse_headers
from select import select
import socket
import sys
from threading import Barrier
import time

from tests.interop import server
from tests.library.consumers import EXAMPLES, HELLO, request, response

# The servers bind .1. Use distinct Linux loopback sources, leaving .1 for
# the startup probe so it cannot race with the first admission.
A, B = "127.0.0.2", "127.0.0.3"
GET = request(b"GET", b"/")
CLOSE = request(b"GET", b"/", b"Connection: close\r\n")
WAIT = 2  # Test observation window, below the ten-second head timeout.
LIMIT = 2


class AdmittedOverLimit(AssertionError):
    """The altered build must actually serve the excess request."""


def connect(stack, port, source):
    peer = stack.enter_context(socket.create_connection(
        ("127.0.0.1", port), timeout=WAIT, source_address=(source, 0)))
    return peer, stack.enter_context(peer.makefile("rb"))


def hello(pair, data=GET):
    peer, reader = pair
    peer.sendall(data)
    response(reader, 200, HELLO)


def refused(reader, line):
    if line.startswith(b"HTTP/1.1 200 "):
        raise AdmittedOverLimit("served a third connection from one address")
    assert line.startswith(b"HTTP/1.1 503 "), line
    headers = parse_headers(reader)
    assert headers.get_all("Content-Length") == ["0"], headers
    assert headers.get("Connection", "").lower() == "close", headers
    assert "Transfer-Encoding" not in headers, headers
    assert reader.read() == b""


def over_limit(port):
    with ExitStack() as stack:
        extra, reader = connect(stack, port, A)
        # Send nothing. Requiring even a request line before refusing this
        # connection would leave a worker occupied by a silent peer.
        if not select([extra], [], [], WAIT)[0]:
            extra.sendall(GET)
            refused(reader, reader.readline())
            raise AssertionError("refusal waited for a request")
        refused(reader, reader.readline())


def recovery(stack, port):
    # FIN can reach the client just before the listener releases its charge.
    # Until that release only a complete 503 is an acceptable response.
    deadline = time.monotonic() + WAIT
    while True:
        pair = connect(stack, port, A)
        peer, reader = pair
        if not select([peer], [], [], .02)[0]:
            hello(pair)
            return pair
        refused(reader, reader.readline())
        if time.monotonic() >= deadline:
            raise AssertionError("address capacity never returned")
        time.sleep(.01)


def boundary(port):
    with ExitStack() as stack:
        first, second = (connect(stack, port, A) for _ in range(LIMIT))
        hello(first)
        hello(second)
        # One active upload and one idle keep-alive must both count.
        first[0].sendall(request(b"POST", b"/echo", b"Content-Length: 2\r\nExpect: 100-continue\r\n") + b"a")
        assert first[1].readline().startswith(b"HTTP/1.1 100 ")
        assert first[1].readline() == b"\r\n"
        over_limit(port)
        other = connect(stack, port, B)
        hello(other, request(b"GET", b"/", b"X-Forwarded-For: 127.0.0.2\r\n"))
        hello(second)
        first[0].sendall(b"b")
        response(first[1], 200, b"ab")
        hello(first, CLOSE)
        first[0].shutdown(socket.SHUT_WR)
        assert first[1].read() == b""
        replacement = recovery(stack, port)
        over_limit(port)
        for live in (second, other, replacement):
            hello(live)


def contenders(port):
    # Hold every winner until all replies are known. This is independent of
    # which accept worker wins, and never needs more than six global slots.
    count = 6
    ready = Barrier(count, timeout=WAIT)
    with ExitStack() as stack, ThreadPoolExecutor(max_workers=count) as pool:
        def attempt(resources):
            ready.wait()
            peer, reader = connect(resources, port, "127.0.0.4")
            try:
                peer.sendall(GET)
                line = reader.readline()
            except (BrokenPipeError, ConnectionResetError):
                # The refusal can race bytes already sent by this client.
                # The silent over-limit case separately requires a clean 503.
                return None
            if line.startswith(b"HTTP/1.1 200 "):
                fields = parse_headers(reader)
                assert fields.get_all("Content-Length") == [str(len(HELLO))]
                assert "Transfer-Encoding" not in fields
                assert reader.read(len(HELLO)) == HELLO
                return peer, reader
            try:
                refused(reader, line)
            except ConnectionResetError:
                pass
            return None

        # All peers belong to the main thread even if a future raises.
        resources = [stack.enter_context(ExitStack()) for _ in range(count)]
        winners = [pair for pair in pool.map(attempt, resources) if pair]
        assert len(winners) == LIMIT, f"{len(winners)} admitted out of {count}"
        for pair in winners:
            hello(pair)


def check(name, command=None):
    if not __debug__:
        raise RuntimeError("run without -O")
    default, port = EXAMPLES[name]
    cmd = (command or default) + [str(port)]
    with server(cmd + [str(LIMIT)], port):
        boundary(port)
        contenders(port)
    for args in ([], ["0"]):
        with server(cmd + args, port), ExitStack() as stack:
            clients = [connect(stack, port, A) for _ in range(LIMIT + 1)]
            for pair in clients:
                hello(pair)
    print(name, "address limit, recovery, concurrent admission and disabled defaults passed", flush=True)


if __name__ == "__main__":
    for language in sys.argv[1:] or EXAMPLES:
        check(language)
