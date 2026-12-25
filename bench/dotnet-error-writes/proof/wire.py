"""Compare complete Direct replies through orderly TCP EOF, including altered builds."""
from email.utils import format_datetime, parsedate_to_datetime
from pathlib import Path
import socket

from tests.interop import server

PORT = 18094
POST = b"POST /echo HTTP/1.1\r\nHost: example.org\r\n"
COMPLETE = POST + b"Content-Length: 1\r\n\r\nx"
PARTIAL = POST + b"Content-Length: 2\r\n\r\nx"
# Session rejects an unsupported expectation before the fixture selects a route.
REFUSED = POST + b"Expect: unsupported\r\nContent-Length: 0\r\n\r\n"


def reply(reader, status, tail):
    prefix = b"HTTP/1.1 " + status + b"\r\nDate: "
    actual = reader.read(len(prefix))
    if actual != prefix:
        raise AssertionError((prefix, actual))
    # RFC 9110 §5.6.7. A lenient date parse alone also accepts obsolete forms.
    date = reader.read(29).decode("ascii")
    if format_datetime(parsedate_to_datetime(date), usegmt=True) != date:
        raise AssertionError(date)
    actual = reader.read(len(tail))
    if actual != tail:
        raise AssertionError((tail, actual))


def check(dll: Path, change: str):
    if change not in ("baseline", "status", "getter", "close", "length"):
        raise ValueError(change)
    fallback = b"401 " if change == "status" else b"400 "
    refused = b"418 " if change == "getter" else b"417 "
    close = b"" if change == "close" else b"Connection: close\r\n"
    length = b"1" if change == "length" else b"0"
    fields = b"\r\n" + close + b"Content-Length: " + length + b"\r\n\r\n"
    with server(["dotnet", str(dll), "serve"], PORT):
        for request, status in ((PARTIAL, fallback), (REFUSED, refused)):
            for prior in (False, True):
                with socket.create_connection(("127.0.0.1", PORT), timeout=5) as peer:
                    peer.sendall((COMPLETE if prior else b"") + request)
                    peer.shutdown(socket.SHUT_WR)
                    with peer.makefile("rb") as reader:
                        if prior:
                            reply(reader, b"200 OK", b"\r\nContent-Length: 1\r\n\r\nx")
                        reply(reader, status, fields)
                        # Even the altered length advertises a byte it never sends.
                        if reader.read(1) != b"":
                            raise AssertionError("Unexpected bytes after final head")
    print(f"{change}: fresh and pipelined {int(fallback)}/{int(refused)}, close={bool(close)}, "
          f"length={int(length)}, empty body and EOF")
