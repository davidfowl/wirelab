"""Blood and Rattle handlers that take an upload one piece at a time (#356).

A slow client holds no worker between two pieces. The programs here answer the
same requests as the example servers, so most checks are those of slow_bodies.
See "What if a handler reads its upload as it arrives?" in spec/CONNECTIONS.md."""
import socket
import sys
import time

from tests.interop import server
from tests.library import slow_bodies
from tests.library.consumers import HELLO, request, response
from tests.library.quiet_connections import GET, close, connect, get

PORT = 18107
PROGRAMS = {"blood": ["tests/library/blood/checks", "--receive"], "rattle": ["src/rattle/bazel-bin/handler_checks", "--receive"]}
CHUNKED = b"Transfer-Encoding: chunked\r\n"


def post(path, content, chunk=None, trailers=b""):
    if chunk is None:
        return request(b"POST", path, b"Content-Length: %d\r\n" % len(content)) + content
    parts = [content[at:at + chunk] for at in range(0, len(content), chunk)]
    return request(b"POST", path, CHUNKED) + b"".join(b"%x\r\n%s\r\n" % (len(part), part) for part in parts) + b"0\r\n" + trailers + b"\r\n"


def whole(port):
    """Every size and framing, with a request behind it."""
    count = 0
    for size in (0, 1, 3, 65535, 65536, 65537, 3 << 20):
        content = bytes(range(251)) * (size // 251 + 1)
        content = content[:size]
        for data in (post(b"/echo", content), post(b"/echo", content, 50000), *([post(b"/after", content, 2 if size < 9 else 7919)] if size >= 3 else [])):
            with connect(port) as peer, peer.makefile("rb") as reader:
                peer.sendall(data + GET)
                response(reader, 200, content)
                response(reader, 200, HELLO)
                count += 1
        with connect(port) as peer, peer.makefile("rb") as reader:
            peer.sendall(post(b"/down", content) + GET)
            response(reader, 200, b"d" * size)
            response(reader, 200, HELLO)
    fields = b"X-End: yes\r\nX-More: b\r\n"
    with connect(port) as peer, peer.makefile("rb") as reader:
        peer.sendall(post(b"/fields", b"abc", 2, fields) + post(b"/drained", b"abc", 2, fields) + request(b"GET", b"/echo") + GET)
        response(reader, 200, b"x-end x-more")
        response(reader, 200, b"both")
        response(reader, 200, b"")
        response(reader, 200, HELLO)
    return f"{count} uploads"


def live(port):
    """The handler gets each part as it comes, and can answer before the end."""
    for wait, first, rest in ((0, b"3\r\nabc\r\n", b"1\r\n!\r\n"), (.4, b"3\r\nabc\r\n", b"1\r\n!\r\n"), (.4, b"5\r\nabc", b"!")):
        with connect(port) as peer, peer.makefile("rb") as reader:
            peer.sendall(request(b"POST", b"/early", CHUNKED) + first)
            time.sleep(wait)
            started = time.monotonic()
            peer.sendall(rest)
            assert (response(reader, 200, b"early")["Connection"] or "").lower() == "close"
            assert reader.read() == b""
            assert time.monotonic() - started < 1
    return "an answer to the second of two parts"


def misuse(port):
    """A handler that breaks the rules gives a closing 500."""
    for path in (b"/none", b"/again", b"/both"):
        for pause in (0, .4):
            with connect(port) as peer, peer.makefile("rb") as reader:
                data = post(path, b"hello")
                peer.sendall(data[:-2])
                time.sleep(pause)
                # The server may have refused already.
                try:
                    peer.sendall(data[-2:] + GET)
                except (BrokenPipeError, ConnectionResetError):
                    pass
                assert (response(reader, 500, b"")["Connection"] or "").lower() == "close", path
                try:
                    assert reader.read() == b"", path
                except ConnectionResetError:
                    pass
    return "3 mistakes"


def left(port):
    """Clients that leave, or stay silent, do not take a worker with them."""
    peers = [connect(port) for _ in range(40)]
    for index, peer in enumerate(peers):
        peer.sendall(post(b"/echo", b"x" * 100000, 5000)[:300 * index + 100])
    time.sleep(.4)
    for peer in peers[::2]:
        peer.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, b"\1\0\0\0\0\0\0\0")
        peer.close()
    with connect(port) as fresh:
        started = time.monotonic()
        get(fresh, 2)
        waited = time.monotonic() - started
    close(peers[1::2])
    return f"a new client waited {waited * 1000:.0f} ms"


TESTS = (whole, live, misuse, left, slow_bodies.half, slow_bodies.splits, slow_bodies.large, slow_bodies.trickle,
         slow_bodies.refusals, slow_bodies.expected)


def check(name="blood", command=None, only=None):
    command = command or PROGRAMS[name]
    # The second program accepts each socket itself and serves one at a time.
    for own, tests in (("", TESTS), ("-owned", (whole, live, misuse, slow_bodies.refusals, slow_bodies.expected))):
        tests = [one for one in tests if only in (None, one)]
        if tests:
            with server([command[0], command[1] + own, str(PORT)], PORT):
                for one in tests:
                    print(f"{name}{own} {one.__name__}: {one(PORT)}", flush=True)


if __name__ == "__main__":
    if not __debug__:
        sys.exit("run without -O")
    for name in sys.argv[1:] or PROGRAMS:
        check(name)
