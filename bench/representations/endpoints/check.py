"""Check endpoint isolation with small, deterministic reservations over real sockets."""
import argparse
from contextlib import ExitStack, contextmanager
from http.client import parse_headers
from pathlib import Path
import socket

from tests.interop import server
from tests.library.admission import CLOSE, GRANT, connection
from tests.library.consumers import HELLO, request, response

PORT = 19648
ADDRESS = ("127.0.0.1", PORT)
PAIR = b"X-Trace: one\r\nx-trace: two\r\n"
CHUNKS = b"Transfer-Encoding: chunked\r\n"
ONE = b"Content-Length: 1\r\n"


def head(path=b"/echo", framing=CHUNKS, method=b"POST"):
    return request(method, path, PAIR + framing + GRANT + CLOSE)


def reject(packet, status):
    with connection(ADDRESS) as (peer, reader):
        peer.sendall(packet)
        fields = response(reader, status, b"")
        assert fields["Connection"].lower() == "close"
        assert reader.read(1) == b""


def no_content(reader):
    assert reader.readline().startswith(b"HTTP/1.1 204 ")
    fields = parse_headers(reader)
    assert "Transfer-Encoding" not in fields and "Content-Length" not in fields


@contextmanager
def hold(path=b"/echo", framing=CHUNKS, payload=b"a"):
    with connection(ADDRESS) as (peer, reader):
        peer.sendall(head(path, framing))
        assert reader.readline().startswith(b"HTTP/1.1 100 ")
        assert reader.readline() == b"\r\n"
        yield
        if framing == CHUNKS:
            peer.sendall(b"%x\r\n" % len(payload) + payload + b"\r\n0\r\n\r\n")
        else:
            peer.sendall(payload)
        if path == b"/upload":
            no_content(reader)
        else:
            response(reader, 200, payload)
        assert reader.read(1) == b""


def healthy():
    with connection(ADDRESS) as (peer, reader):
        peer.sendall(request(b"GET", b"/", CLOSE))
        response(reader, 200, HELLO)
        assert reader.read(1) == b""


def budget(endpoints):
    # The same 8 KiB byte pool covers one listener-wide reservation or two
    # 4 KiB endpoint reservations. Neither should leave room for one more byte.
    with ExitStack() as stack:
        stack.enter_context(hold())
        if endpoints:
            stack.enter_context(hold())
        reject(head(framing=ONE), 503)
        healthy()
        if endpoints:
            # Streaming uses no buffered credit. Its second caller cannot
            # borrow the fourth global permit when the local gate is full.
            with hold(b"/upload"):
                reject(head(b"/upload", ONE), 503)
                healthy()
    with hold(framing=ONE):
        pass


def interrupt(path):
    # As in tests.library.consumers, end input before the last declared byte.
    # Admission has already succeeded, so the failed read must return its grant.
    with connection(ADDRESS) as (peer, reader):
        peer.sendall(head(path, ONE))
        assert reader.readline().startswith(b"HTTP/1.1 100 ")
        assert reader.readline() == b"\r\n"
        peer.shutdown(socket.SHUT_WR)
        response(reader, 400, b"")
        assert reader.read(1) == b""


def endpoint_checks():
    # Method, query, and body mode can all change on the same connection.
    with connection(ADDRESS) as (peer, reader):
        peer.sendall(request(b"GET", b"/?v=1", PAIR) +
                     request(b"POST", b"/upload", ONE) + b"x" +
                     request(b"POST", b"/echo?q", PAIR + ONE) + b"y" +
                     request(b"GET", b"/", CLOSE))
        response(reader, 200, HELLO)
        no_content(reader)
        response(reader, 200, b"y")
        response(reader, 200, HELLO)
        assert reader.read(1) == b""
    reject(head(b"/echo", ONE, b"PUT"), 404)
    reject(head(b"/", ONE, b"GET"), 413)
    for path, limit in [(b"/echo", 4096), (b"/upload", 6144)]:
        reject(head(path, b"Content-Length: %d\r\n" % (limit + 1)), 413)
        chunk = b"%x\r\n" % limit + b"x" * limit + b"\r\n"
        reject(request(b"POST", path, PAIR + CHUNKS + CLOSE) + chunk + b"1\r\ny\r\n0\r\n\r\n", 413)
        interrupt(path)
        with hold(path, payload=b"x" * limit):
            pass
    # Same route, different messages. The first two grants leave exactly
    # one byte. The third fits, then a fourth still has a permit but no bytes.
    with hold(), hold(framing=b"Content-Length: 4095\r\n", payload=b"x" * 4095):
        with hold(framing=ONE):
            reject(head(framing=ONE), 503)
        with hold(framing=ONE):
            pass
    # One-byte fixed bodies charge only one byte. Four can coexist even
    # though just two chunked bodies can reserve their full decoded cap.
    with ExitStack() as stack:
        for _ in range(4):
            stack.enter_context(hold(framing=ONE))
        reject(head(b"/upload", ONE), 503)
    with hold(b"/upload", ONE):
        pass
    healthy()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("builds", type=Path)
    parser.add_argument("engines", nargs="+", choices=["csharp", "blood", "rust", "native"])
    parser.add_argument("--only", choices=["before", "after"])
    args = parser.parse_args()
    if not __debug__:
        parser.error("enable assertions")
    for version in ("before", "after"):
        if args.only and args.only != version:
            continue
        for engine in args.engines:
            root = args.builds / version
            cmd = ["dotnet", root / "csharp/Example.dll"] if engine == "csharp" else [root / engine]
            with server([*cmd, str(PORT)], PORT):
                budget(version == "after")
                if version == "after":
                    endpoint_checks()
                    budget(True)  # both full charges fit again after errors
            print(version, engine, "passed", flush=True)


if __name__ == "__main__":
    main()
