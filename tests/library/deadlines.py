"""Check absolute phase deadlines over real sockets in the standalone applications.

A request body has BODY_SECONDS from the end of the head, plus one second
for every 64 KiB of content received (#101, spec/TEARDOWN.md). One byte a
second gains nothing. 80 KiB a second is served however long it takes."""
from concurrent.futures import ThreadPoolExecutor
from http.client import parse_headers
import socket
import sys
import time

from tests.interop import server
from tests.library.consumers import EXAMPLES, HELLO, request, response

HEADER_SECONDS = 10
BODY_SECONDS = 30
CONNECT_SECONDS = 5
MAX_BODY = 16 * 1024 * 1024
# 16 KiB every 0.2 s is 80 KiB a second, above the 64 KiB that earn a second.
PIECE, PAUSE = bytes(range(256)) * 64, 0.2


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


def trickle(address):
    """Send one byte a second and return when the server gave up."""
    with socket.create_connection(address, CONNECT_SECONDS) as peer:
        # The largest length the server accepts. Declaring it earns nothing.
        peer.sendall(request(b"POST", b"/echo", b"Content-Length: %d\r\n" % MAX_BODY))
        start = time.monotonic()
        peer.settimeout(1)
        while (elapsed := time.monotonic() - start) < BODY_SECONDS * 1.35:
            try:
                data = peer.recv(1)
            except socket.timeout:
                try:
                    peer.sendall(b"a")
                    continue
                except OSError:
                    break
            except OSError:
                break
            assert data == b"", ("expected a silent timeout", data)
            break
        elapsed = time.monotonic() - start
        assert BODY_SECONDS - 0.5 <= elapsed < BODY_SECONDS * 1.35, f"trickled upload ended after {elapsed:.2f} s"
        return round(elapsed, 2)


def steady(address):
    """Upload at 80 KiB a second for longer than BODY_SECONDS and require the echo."""
    count = int((BODY_SECONDS + 5) / PAUSE)
    with socket.create_connection(address, CONNECT_SECONDS) as peer, peer.makefile("rb") as reader:
        peer.sendall(request(b"POST", b"/echo", b"Content-Length: %d\r\n" % (count * len(PIECE))))
        start = time.monotonic()
        try:
            for i in range(count):
                time.sleep(max(0, start + i * PAUSE - time.monotonic()))
                peer.sendall(PIECE)
            took = time.monotonic() - start
            peer.settimeout(15)
            line = reader.readline()
        except OSError as error:
            raise AssertionError(f"steady upload cut off after {time.monotonic() - start:.2f} s: {error!r}") from error
        assert took > BODY_SECONDS, f"steady upload took only {took:.2f} s"
        assert line.startswith(b"HTTP/1.1 200 "), f"steady upload of {took:.2f} s got {line!r}"
        fields = parse_headers(reader)
        assert fields.get_all("Content-Length") == [str(count * len(PIECE))], fields
        for _ in range(count):
            assert reader.read(len(PIECE)) == PIECE, "steady upload echoed different bytes"
        return round(took, 2)


def check(language):
    cmd, port = EXAMPLES[language]
    address = ("127.0.0.1", port)
    with server(cmd + [str(port)], port), ThreadPoolExecutor(max_workers=2) as uploads:
        # These two run beside the checks below, on their own connections.
        trickled, served = uploads.submit(trickle, address), uploads.submit(steady, address)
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
        trickled, served = trickled.result(), served.result()
    print(language, "idle after a reply", idle, "s, second head", head, "s, chunk through incomplete trailers", body,
          "s, one byte a second cut off after", trickled, "s, 80 KiB a second served after", served,
          "s, fresh connection served", flush=True)


if __name__ == "__main__":
    with ThreadPoolExecutor(max_workers=len(EXAMPLES)) as pool:
        list(pool.map(check, sys.argv[1:] or EXAMPLES))
