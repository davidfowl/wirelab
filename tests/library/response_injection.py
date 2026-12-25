"""A handler returns a field name or value that holds a byte the wire forbids.

CVE-2016-2216 and CVE-2016-5325 in Node.js, and two in Apache httpd, were
response splitting: a handler passed CR LF into a field and the server wrote
it. Each library must refuse the whole response and close."""
import socket
import sys

from tests.interop import server
from tests.library.handlers import APPS

# RFC 9110 §5.1: a name is a token. §5.5: a value has no CR, LF or NUL. We
# also refuse the other control bytes and DEL, and allow a tab.
TOKEN = set(b"!#$%&'*+-.^_`|~0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz")
NAMES = [byte for byte in range(256) if byte not in TOKEN]
VALUES = [byte for byte in range(128) if (byte < 32 and byte != 9) or byte == 127]
SUCCESSOR = b"GET /ok HTTP/1.1\r\nHost: x\r\n\r\n"


def ask(port, where, byte):
    with socket.create_connection(("127.0.0.1", port), 6) as peer:
        peer.settimeout(6)
        peer.sendall(b"GET /inject/%s/%02x HTTP/1.1\r\nHost: x\r\n\r\n" % (where, byte) + SUCCESSOR)
        data = b""
        try:
            while chunk := peer.recv(65536):
                data += chunk
        except ConnectionResetError:
            pass
        except socket.timeout:
            raise AssertionError(f"/inject/{where.decode()}/{byte:02x}: no close in 6 s, got {data[:60]!r}") from None
    return data


def check(name):
    command, port = APPS[name]
    with server(command + [str(port)], port):
        # The route works: an allowed byte comes back in the field, and the
        # successor on the same connection gets its own reply.
        for where, byte, expected in ((b"n", ord("A"), b"x-inaject: x"), (b"v", ord("A"), b"x-injected: aab"), (b"v", 9, b"x-injected: a\tb")):
            data = ask(port, where, byte)
            assert data.startswith(b"HTTP/1.1 200") and expected in data.lower(), f"{name}: control {where!r} {byte}: {data[:120]!r}"
            assert data.count(b"HTTP/1.1 ") == 2, f"{name}: control {where!r} {byte}: the successor was not served"
        refused = 0
        for where, forbidden in ((b"n", NAMES), (b"v", VALUES)):
            for byte in forbidden:
                data = ask(port, where, byte)
                what = f"{name}: byte 0x{byte:02x} in a field {'name' if where == b'n' else 'value'}"
                assert data.count(b"HTTP/1.1 ") == 1, f"{what}: {data.count(b'HTTP/1.1 ')} responses"
                head, _, body = data.partition(b"\r\n\r\n")
                assert head.startswith(b"HTTP/1.1 500 "), f"{what}: {head[:40]!r}"
                lower = head.lower()
                assert b"x-in" not in lower, f"{what}: the field reached the wire"
                assert b"connection: close" in lower and body == b"", f"{what}: {head!r} {body[:20]!r}"
                refused += 1
    print(name, f"refused {refused} forbidden bytes in handler field names and values, one 500 each, then closed", flush=True)


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("run without -O")
    for name in sys.argv[1:] or ("csharp", "blood", "rattle"):
        check(name)
