"""An HTTP/1.0 client asks a handler that streams. It must get no chunks.

RFC 9112 §6.1: a server must not send a transfer coding to an HTTP/1.0 client.
A reply of unknown length ends when the server closes (#106)."""
import socket
import sys

from tests.interop import server
from tests.library.handlers import APPS

# Blood still sends chunks here. Its reply path cannot learn the client's
# version without changing code that the IR proofs pin. See the issue.
KNOWN = {"blood"}


def fetch(port, path, version, extra=b""):
    with socket.create_connection(("127.0.0.1", port), 6) as peer:
        peer.settimeout(6)
        peer.sendall(b"GET " + path + b" HTTP/" + version + b"\r\nHost: x\r\nConnection: close\r\n" + extra + b"\r\n")
        data = b""
        while chunk := peer.recv(65536):
            data += chunk
    head, _, body = data.partition(b"\r\n\r\n")
    return head.lower(), body


def dechunk(body):
    out = b""
    while True:
        line, _, body = body.partition(b"\r\n")
        size = int(line.split(b";")[0], 16)
        if size == 0:
            return out
        out, body = out + body[:size], body[size + 2:]


def check(name):
    command, port = APPS[name]
    with server(command + [str(port)], port):
        # What the stream holds, as an HTTP/1.1 client sees it.
        head, body = fetch(port, b"/stream", b"1.1")
        assert b"transfer-encoding: chunked" in head, f"{name}: the control is not chunked"
        expected = dechunk(body)
        assert expected, f"{name}: the control stream is empty"

        head, body = fetch(port, b"/stream", b"1.0")
        assert head.startswith(b"http/1.1 200"), f"{name}: {head[:30]!r}"
        if name in KNOWN:
            assert b"transfer-encoding" in head, f"{name}: no longer chunked for HTTP/1.0. Remove it from KNOWN."
            print(name, "KNOWN LIMIT: a stream of unknown length is still chunked for HTTP/1.0", flush=True)
        else:
            assert b"transfer-encoding" not in head and b"content-length" not in head, f"{name}: framing sent to HTTP/1.0: {head!r}"
            assert b"connection: close" in head, f"{name}: no close announced"
            assert body == expected, f"{name}: body {body[:40]!r}, expected {expected[:40]!r}"

        # A stream of known length keeps its length. Trailers are dropped.
        for path in (b"/stream/fixed", b"/stream/tail"):
            control, wanted = fetch(port, path, b"1.1", b"TE: trailers\r\n")
            if b"transfer-encoding: chunked" in control:
                wanted = dechunk(wanted)
            head, body = fetch(port, path, b"1.0", b"TE: trailers\r\n")
            assert b"transfer-encoding" not in head and b"trailer:" not in head, f"{name} {path}: {head!r}"
            assert b"content-length: %d" % len(wanted) in head, f"{name} {path}: {head!r}"
            assert body == wanted, f"{name} {path}: body {body!r}, expected {wanted!r}"
    print(name, "HTTP/1.0 got no chunks, no trailers, and a close" if name not in KNOWN else "HTTP/1.0 sized streams got a length and no trailers", flush=True)


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("run without -O")
    for name in sys.argv[1:] or ("csharp", "blood", "rattle"):
        check(name)
