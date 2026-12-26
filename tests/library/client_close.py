"""A request that says close is the last one on its connection.

Each client writes `Connection: close` itself, reads the final response, ends the
connection without waiting for the peer and refuses another send. The peer here
never closes first and never says close, so only the request can decide it.
Run `python -m tests.library.client_close`, with the names of the clients to try
fewer than three."""
from pathlib import Path
import socket
import subprocess
import sys

from tests.library.clients import STREAMING

EMPTY = b"HTTP/1.1 204 No Content\r\nConnection: keep-alive\r\n\r\n"
SIZED = b"HTTP/1.1 200 OK\r\nConnection: keep-alive\r\nContent-Length: 2\r\n\r\nok"
HINT = b"HTTP/1.1 103 Early Hints\r\n\r\n"
GRANT = b"HTTP/1.1 100 Continue\r\n\r\n"
CLOSE = b"Connection: close\r\n"
# What the client does: the bytes it must write, each with the reply they get,
# and what it must then report. HOST stands for its Host line.
KINDS = {
    "get": ([(b"GET /1 HTTP/1.1\r\nHOSTX-Test: one\r\n" + CLOSE + b"\r\n", HINT + SIZED)], b"200 0"),
    "expect": ([(b"POST /1 HTTP/1.1\r\nHOST" + CLOSE + b"Expect: 100-continue\r\nContent-Length: 1\r\n\r\n", GRANT), (b"a", SIZED)], b"200 0"),
    "upload": ([(b"POST /1 HTTP/1.1\r\nHOST" + CLOSE + b"Transfer-Encoding: chunked\r\n\r\n1\r\na\r\n0\r\n\r\n", EMPTY)], b"204 0"),
    "pipeline": ([(b"GET /1 HTTP/1.1\r\nHOST\r\nGET /2 HTTP/1.1\r\nHOST" + CLOSE + b"\r\n", SIZED + EMPTY)], b"200 204 0"),
}


def exactly(peer, size):
    """Up to this many bytes. Fewer if the client ends its side or falls silent."""
    data = b""
    try:
        while len(data) < size and (more := peer.recv(size - len(data))):
            data += more
    except TimeoutError:
        pass
    return data


def check(listener, name, command):
    port = listener.getsockname()[1]
    host = b"Host: 127.0.0.1:%d\r\n" % port
    for kind, (steps, report) in KINDS.items():
        client = subprocess.Popen([*command, "--close", str(port), kind], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        with client, listener.accept()[0] as peer:
            peer.settimeout(5)
            for wanted, answer in steps:
                wanted = wanted.replace(b"HOST", host)
                seen = exactly(peer, len(wanted))
                assert seen == wanted, f"{name}, {kind}: wrote {seen!r}, expected {wanted!r}"
                peer.sendall(answer)
            seen = client.stdout.readline().strip()
            assert seen == report, f"{name}, {kind}: reported {seen!r}, expected {report!r}"
            # The client program is still running and waits for a line from us.
            try:
                after = peer.recv(100)
            except TimeoutError:
                after = None
            assert after == b"", f"{name}, {kind}: expected the end of the stream after the final response, got {after!r}"
            client.stdin.write(b"\n")
            client.stdin.flush()
            seen = client.stdout.readline().strip()
            assert seen == b"refused", f"{name}, {kind}: a send after the last request gave {seen!r}"
    # Close on any request but the last is refused before a byte is written, and the connection stays usable.
    client = subprocess.Popen([*command, "--close", str(port), "middle"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    with client, listener.accept()[0] as peer:
        peer.settimeout(5)
        client.stdin.write(b"\n")
        client.stdin.flush()
        wanted = b"GET /3 HTTP/1.1\r\n" + host + b"\r\n"
        seen = exactly(peer, len(wanted))
        assert seen == wanted, f"{name}, close before the last request: wrote {seen!r}"
        peer.sendall(EMPTY)
        seen = client.communicate(timeout=10)[0].split()
        assert seen == [b"invalid", b"1", b"204"], f"{name}, close before the last request: {seen}"


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O for socket assertions")
    for name in sys.argv[1:] or STREAMING:
        if name == "rattle":
            binary = Path(STREAMING[name][0])
            assert binary.read_bytes() == binary.with_suffix(".verdict").read_bytes()
        with socket.create_server(("127.0.0.1", 0)) as listener:
            listener.settimeout(10)
            check(listener, name, STREAMING[name])
        print(f"{name}: wrote Connection: close itself in {len(KINDS)} kinds of request, closed after the final response, "
              f"refused another send, and refused close before the last request of a pipeline", flush=True)
