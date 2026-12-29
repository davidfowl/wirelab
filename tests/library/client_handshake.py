"""A caller adds its own fields to an Upgrade or CONNECT, and reads a refusal.

The peer is a scripted socket. RFC 9110 §§7.8, 9.3.6 and 11.7.1, RFC 9112 §6.3.
Run `python -m tests.library.client_handshake`, with the names of the clients to
try fewer than three."""
from pathlib import Path
import socket
import subprocess
import sys

from tests.library.client_reuse import request
from tests.library.clients import STREAMING

WAIT, SHORT = 10000, 400
UPGRADE = ("upgrade", "/chat", "websocket")
CONNECT = ("connect", "far.test:443", "-")
GET = b"GET /chat HTTP/1.1\r\nHost: origin.test\r\nConnection: Upgrade\r\nUpgrade: websocket\r\n"
TUNNEL = b"CONNECT far.test:443 HTTP/1.1\r\nHost: far.test:443\r\n"
KEY = [("Sec-WebSocket-Key", "dGhlIHNhbXBsZSBub25jZQ=="), ("Sec-WebSocket-Version", "13"), ("X-Two", "a"), ("x-two", "b")]
LOGIN = [("Proxy-Authorization", "Basic dGVzdDoxMjM="), ("Date", "Thu, 01 Jan 1970 00:00:00 GMT")]
SWITCHED = b"HTTP/1.1 101 Switching Protocols\r\nConnection: Upgrade\r\nUpgrade: WebSocket\r\nSec-WebSocket-Accept: s3p\r\n\r\n"

RESERVED = ["Host", "Connection", "UPGRADE", "Content-Length", "transfer-encoding", "TE", "Trailer", "Expect",
            "Keep-Alive", "Proxy-Connection"]
INVALID = {
    **{f"a caller's {name}": [(name, "x")] for name in RESERVED},
    "a line end in a value": [("X-A", "b\r\nX-B: c")],
    "a bare line feed in a value": [("X-A", "b\nc")],
    "a colon in a name": [("X-A:", "b")],
    "an empty name": [("", "b")],
    "a reserved name after a good one": [("X-A", "b"), ("Host", "other.test")],
    "a head over 64 KiB": [("X-A", "b" * 8000)] * 9,
}

BIG = bytes(range(256)) * 1000
# The reply, the status, the fields, the trailers and the body that the caller must see.
REFUSED = {
    "a login challenge": (b"407 No\r\nProxy-Authenticate: Basic realm=\"a\"\r\nContent-Length: 5\r\n\r\nlogin",
                          407, b"proxy-authenticate:Basic realm=\"a\"\ncontent-length:5\n", b"", b"login"),
    "chunks and a trailer": (b"403 No\r\nTransfer-Encoding: chunked\r\n\r\n2\r\nno\r\n0\r\nX-End: 1\r\n\r\n",
                             403, b"transfer-encoding:chunked\n", b"x-end:1\n", b"no"),
    "a body that the end of the stream closes": (b"503 Busy\r\n\r\nbusy", 503, b"", b"", b"busy"),
    "no body and close": (b"429 Wait\r\nConnection: close\r\nContent-Length: 0\r\n\r\n",
                          429, b"connection:close\ncontent-length:0\n", b"", b""),
    "another protocol required": (b"426 Other\r\nConnection: Upgrade\r\nUpgrade: other/2, third\r\nContent-Length: 1\r\n\r\nx",
                                  426, b"connection:Upgrade\nupgrade:other/2, third\ncontent-length:1\n", b"", b"x"),
    "an early hint first": (b"103 Early\r\nLink: </a>\r\n\r\nHTTP/1.1 404 No\r\nContent-Length: 2\r\n\r\nno",
                            404, b"content-length:2\n", b"", b"no"),
    "a long body": (b"400 No\r\nContent-Length: %d\r\n\r\n" % len(BIG) + BIG, 400, b"content-length:%d\n" % len(BIG), b"", BIG),
}
# A server may ignore the offer and answer the GET (RFC 9110 §7.8).
IGNORED = {"an ordinary answer": (b"200 OK\r\nContent-Length: 2\r\n\r\nok", 200, b"content-length:2\n", b"", b"ok"),
           "an answer without content": (b"204 None\r\nX-A: 1\r\n\r\n", 204, b"x-a:1\n", b"", b"")}
BROKEN = {
    "two lengths": b"407 No\r\nContent-Length: 1\r\nContent-Length: 1\r\n\r\nx",
    "a length beside chunks": b"407 No\r\nContent-Length: 3\r\nTransfer-Encoding: chunked\r\n\r\n0\r\n\r\n",
    "a body cut short": b"407 No\r\nContent-Length: 5\r\n\r\nlogi",
    "chunks cut short": b"407 No\r\nTransfer-Encoding: chunked\r\n\r\n2\r\nno\r\n0\r\n",
    "a body over 16 MiB": b"407 No\r\nContent-Length: 16777217\r\n\r\n",
    "a folded field": b"407 No\r\nX-A: 1\r\n 2\r\nContent-Length: 0\r\n\r\n",
    "a head cut short": b"407 No\r\nContent-Length: 0\r\n",
    "a switch without a protocol": b"101 Go\r\nConnection: Upgrade\r\n\r\n",
    "a switch to another protocol": b"101 Go\r\nConnection: Upgrade\r\nUpgrade: other\r\n\r\n",
    "a status of 600": b"600 No\r\nContent-Length: 0\r\n\r\n",
}


def start(command, port, operation, fields=(), wait=WAIT):
    kind, target, protocol = operation
    pairs = [part for field in fields for part in field]
    return subprocess.Popen([*command, "--handshake", str(port), str(wait), kind, target, protocol, *pairs],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)


def answered(peer):
    try:
        return peer.recv(4, socket.MSG_WAITALL) == b"ping"
    except TimeoutError:
        return False


def talk(listener, command, operation, wire, fields=(), *, width=0, then=b"", wait=WAIT, hold=False):
    """The request, what the caller printed and the exit code."""
    client = start(command, listener.getsockname()[1], operation, fields, wait)
    with client, listener.accept()[0] as peer:
        peer.settimeout(10)
        head = request(peer)
        if width:
            peer.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        for at in range(0, len(wire), width or len(wire) or 1):
            peer.sendall(wire[at:at + (width or len(wire))])
        if then and answered(peer):
            peer.sendall(then)
        elif not hold:
            peer.shutdown(socket.SHUT_WR)
        output, errors = client.communicate(timeout=10)
        # The client leaves nothing behind and asks nothing more.
        try:
            assert peer.recv(1) == b"", "the client sent more"
        except ConnectionResetError:
            pass
    return head, output, client.returncode, errors


def sent(name, listener, command):
    for operation, line, fields, status, reply in (
            (UPGRADE, GET, KEY, 101, SWITCHED),
            (CONNECT, TUNNEL, LOGIN, 200, b"HTTP/1.1 200 OK\r\nVia: 1.1 p\r\nContent-Length: 9\r\n\r\n"),
            # What Apache and Tinyproxy send (comparison/forward_proxies).
            (CONNECT, TUNNEL, LOGIN, 200, b"HTTP/1.0 200 Connection established\r\nProxy-agent: p\r\n\r\n")):
        expected = line + b"".join(f"{key}: {value}\r\n".encode() for key, value in fields) + b"\r\n"
        seen = b"".join(key.lower() + b":" + value + b"\n" for key, value in
                        (row.split(b": ") for row in reply.split(b"\r\n")[1:-2]))
        # The new protocol's first bytes come with the head, and later.
        for first in range(5):
            head, output, code, _ = talk(listener, command, operation, reply + b"pong"[:first], fields, then=b"pong"[first:] or b"\0")
            assert head == expected, f"{name}, {operation[0]}: sent {head}"
            assert (output, code) == (b"switched %d\n" % status + seen + b"\npong", 0), f"{name}, {operation[0]}: {output}, {code}"


def local(name, listener, command):
    cases = [(f"{operation[0]}, {label}", operation, fields) for operation in (UPGRADE, CONNECT) for label, fields in INVALID.items()]
    cases += [("one field too many", UPGRADE, [("X-A", "b")] * 98), ("one field too many", CONNECT, [("X-A", "b")] * 100),
              ("no port", ("connect", "far.test", "-"), LOGIN), ("two protocols", ("upgrade", "/", "a, b"), KEY)]
    for label, operation, fields in cases:
        head, output, code, errors = talk(listener, command, operation, b"HTTP/1.1 204 None\r\n\r\n", fields)
        assert head == b"GET /after HTTP/1.1\r\nHost: origin.test\r\n\r\n", f"{name}, {label}: sent {head[:200]}"
        assert (output, code) == (b"invalid then 204\n", 0), f"{name}, {label}: {output}, {code}, {errors}"
    # One fewer is allowed.
    for operation, count in ((UPGRADE, 97), (CONNECT, 99)):
        head, output, code, _ = talk(listener, command, operation, b"HTTP/1.1 403 No\r\nContent-Length: 0\r\n\r\n", [("X-A", "b")] * count)
        assert head.count(b"\r\n") == 102 and output.startswith(b"refused 403\n") and not code, f"{name}, {operation[0]}, {count} fields"
    return len(cases)


def refused(name, listener, command):
    count = 0
    for operation in (UPGRADE, CONNECT):
        for label, (reply, status, fields, trailers, body) in {**REFUSED, **(IGNORED if operation is UPGRADE else {})}.items():
            for width in (0, 1) if len(body) < 100 else (0, 4096):
                _, output, code, errors = talk(listener, command, operation, b"HTTP/1.1 " + reply, KEY, width=width)
                expected = b"refused %d\n" % status + fields + b"\n" + trailers + b"\n" + body
                assert (output, code) == (expected, 0), f"{name}, {operation[0]}, {label}: {output[:300]}, {code}, {errors[-300:]}"
                count += 1
    return count


def older(name, listener, command):
    """RFC 9112 §9.3. A refusal in HTTP/1.0 is read like any other. That version has no switch."""
    for operation in (UPGRADE, CONNECT):
        for width in (0, 1):
            _, output, code, _ = talk(listener, command, operation, b"HTTP/1.0 407 No\r\nProxy-Authenticate: Basic\r\n\r\nlogin", KEY, width=width)
            assert (output, code) == (b"refused 407\nproxy-authenticate:Basic\n\n\nlogin", 0), f"{name}, {operation[0]}, a refusal in HTTP/1.0: {output}, {code}"
        for label, reply in (("a switch in HTTP/1.0", SWITCHED.replace(b"/1.1", b"/1.0")),
                             ("an interim reply in HTTP/1.0", b"HTTP/1.0 100 Continue\r\n\r\nHTTP/1.1 200 OK\r\n\r\n"),
                             ("a closing tunnel in HTTP/1.0", b"HTTP/1.0 200 OK\r\nConnection: close\r\n\r\n")):
            if operation is UPGRADE and "tunnel" in label: continue
            _, output, code, _ = talk(listener, command, operation, reply, KEY)
            assert (output, code) == (b"", 1), f"{name}, {operation[0]}, {label}: {output}, {code}"
    return 9


def broken(name, listener, command):
    cases = [(f"{operation[0]}, {label}", operation, reply) for operation in (UPGRADE, CONNECT) for label, reply in BROKEN.items()]
    cases += [("a closing tunnel", CONNECT, b"200 OK\r\nConnection: close\r\n\r\n")]
    for label, operation, reply in cases:
        _, output, code, _ = talk(listener, command, operation, b"HTTP/1.1 " + reply, KEY)
        assert (output, code) == (b"", 1), f"{name}, {label}: {output[:300]}, {code}"
    # The refusal's body shares the deadline. The peer keeps the connection open.
    for label, reply in (("a body that stops", b"407 No\r\nContent-Length: 5\r\n\r\nlogi"),
                         ("a body without an end", b"407 No\r\n\r\nlogin"),
                         ("a head that stops", b"407 No\r\nContent-Le")):
        for operation in (UPGRADE, CONNECT):
            _, output, code, _ = talk(listener, command, operation, b"HTTP/1.1 " + reply, KEY, wait=SHORT, hold=True)
            assert (output, code) == (b"", 1), f"{name}, {operation[0]}, {label}: {output[:300]}, {code}"
    return len(cases) + 6


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O for socket assertions")
    for name in sys.argv[1:] or STREAMING:
        command = STREAMING[name]
        if name == "rattle":
            binary = Path(command[0])
            assert binary.read_bytes() == binary.with_suffix(".verdict").read_bytes()
        with socket.create_server(("127.0.0.1", 0)) as listener:
            listener.settimeout(10)
            sent(name, listener, command)
            print(f"{name}: sent the caller's fields and switched, kept the connection after {local(name, listener, command)} "
                  f"bad requests, returned {refused(name, listener, command)} refusals whole, read {older(name, listener, command)} in HTTP/1.0 and "
                  f"failed on {broken(name, listener, command)} broken replies", flush=True)
