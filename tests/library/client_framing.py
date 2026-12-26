"""One value has one reader in a response too. The clients refuse what the servers refuse.

Each reply below is legal to read leniently (RFC 9110 §5.6.1, RFC 9112 §6.3).
Run `python -m tests.library.client_framing`, with the names of the clients to
try fewer than three."""
from pathlib import Path
import socket
import subprocess
import sys

from tests.library.client_reuse import request
from tests.library.clients import CLIENTS

CHUNKS = b"1\r\nx\r\n0\r\n\r\n"
CODED, SIZED = b"Transfer-Encoding: ", b"Content-Length: "
REFUSED = [
    ("a comma after chunked", CODED + b"chunked,\r\n", CHUNKS),
    ("a comma before chunked", CODED + b",chunked\r\n", CHUNKS),
    ("an empty Transfer-Encoding line after chunked", CODED + b"chunked\r\n" + CODED + b"\r\n", CHUNKS),
    ("an empty Transfer-Encoding line before chunked", CODED + b"\r\n" + CODED + b"chunked\r\n", CHUNKS),
    ("two chunked lines", CODED + b"chunked\r\n" + CODED + b"chunked\r\n", CHUNKS),
    ("gzip and chunked on two lines", CODED + b"gzip\r\n" + CODED + b"chunked\r\n", CHUNKS),
    ("one length twice in a line", SIZED + b"1, 1\r\n", b"x"),
    ("one length on two lines", SIZED + b"1\r\n" + SIZED + b"1\r\n", b"x"),
    ("one length on two lines, once with a zero in front", SIZED + b"1\r\n" + SIZED + b"01\r\n", b"x"),
    ("a comma after a length", SIZED + b"1,\r\n", b"x"),
    ("an empty length", SIZED + b"\r\n", b""),
]
TAKEN = [
    ("white space around chunked", CODED + b" \tchunked\t \r\n", CHUNKS),
    ("chunked in capitals", CODED + b"CHUNKED\r\n", CHUNKS),
    ("a chunk extension", CODED + b"chunked\r\n", b'1;a="b,c"\r\nx\r\n0;d\r\n\r\n'),
    ("a length with white space around it", SIZED + b"\t1 \r\n", b"x"),
    ("a length with a zero in front", SIZED + b"01\r\n", b"x"),
]


# A caller reads the fields as they were sent: each once, in order, also the
# ones that the client itself acts on.
FIELDS = (b"X-A: 1\r\nConnection: x-hop\r\n" + CODED + b"chunked\r\nX-A: 2\r\n"
          b"Connection: x-other\r\nContent-Type: a/b\r\n")
REPORTED = (b"x-a:1\r\nconnection:x-hop\r\ntransfer-encoding:chunked\r\nx-a:2\r\n"
            b"connection:x-other\r\ncontent-type:a/b\r\n\r\n")


def fields(listener, name, command):
    for method, line, body in (("GET", b"200 1\n", b"x"), ("HEAD", b"200 0\n", b"")):
        client = subprocess.Popen([*command, str(listener.getsockname()[1]), "sections", method],
                                  stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        with client, listener.accept()[0] as peer:
            peer.settimeout(10)
            assert request(peer).startswith(method.encode() + b" ")
            peer.sendall(b"HTTP/1.1 200 OK\r\n" + FIELDS + b"\r\n" + (CHUNKS if body else b""))
            seen = client.communicate(timeout=10)[0]
        assert seen == REPORTED + b"\r\n" + line + body, f"{name}, {method}: the caller got {seen}"


def reply(listener, command, method, wire):
    """What the client prints, its exit code, and whether it asked again."""
    client = subprocess.Popen([*command, str(listener.getsockname()[1]), "paths", method, "/1", "GET", "/2"],
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    with client, listener.accept()[0] as peer:
        peer.settimeout(10)
        assert request(peer).startswith(method.encode() + b" /1 ")
        peer.sendall(wire)
        try:
            second = request(peer)
            if second:
                peer.sendall(b"HTTP/1.1 204 No Content\r\n\r\n")
        except ConnectionResetError:
            second = b""
        output = client.communicate(timeout=10)[0]
    return output, client.returncode, bool(second)


def check(listener, name, command):
    for method in ("GET", "HEAD"):
        # A HEAD reply has no body, but the same fields must be sound.
        size, body = (1, b"x") if method == "GET" else (0, b"")
        for expected, cases in (((b"", 1, False), REFUSED),
                                ((b"200 %d\n" % size + body + b"204 0\n", 0, True), TAKEN)):
            for label, fields, content in cases:
                seen = reply(listener, command, method, b"HTTP/1.1 200 OK\r\n" + fields + b"\r\n" + (content if size else b""))
                assert seen == expected, f"{name}, {method}, {label}: {seen}"


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O for socket assertions")
    for name in sys.argv[1:] or CLIENTS:
        command = CLIENTS[name]
        if name == "rattle":
            binary = Path(command[0])
            assert binary.read_bytes() == binary.with_suffix(".verdict").read_bytes()
        with socket.create_server(("127.0.0.1", 0)) as listener:
            listener.settimeout(10)
            check(listener, name, command)
            fields(listener, name, command)
        print(f"{name}: refused {len(REFUSED)} replies with a repeated or empty framing value and closed, "
              f"took {len(TAKEN)} odd but sound ones, after GET and HEAD, and reported every field once", flush=True)
