"""A client sends nothing more on a connection that holds bytes nobody asked for.

The peer is a scripted socket. It answers one request, and adds a second
response or ends the stream before the client uses the connection again.
Run `python -m tests.library.client_reuse`, with the names of the clients to
try fewer than three."""
from pathlib import Path
import socket
import subprocess
import sys

from tests.library.clients import CLIENTS, STREAMING

EXTRA = b"HTTP/1.1 200 OK\r\nContent-Length: 6\r\n\r\npoison"
EMPTY = b"HTTP/1.1 204 No Content\r\n\r\n"
SWITCH = b"HTTP/1.1 101 Switching Protocols\r\nConnection: upgrade\r\nUpgrade: chat\r\n\r\n"
READ = 8192
# The clients read 8 KiB at a time. A response that ends at a multiple of that
# leaves its unasked successor in the socket and not in the client's buffer.
SIZES = [size + step for size in (READ, 2 * READ, 8 * READ) for step in (-1, 0, 1)]
EVENTS = ("nothing", "extra bytes", "end of stream")
KINDS = {"send": EMPTY, "pipeline": EMPTY, "upgrade": SWITCH}


def response(size):
    """A good response of exactly this many bytes, and its body."""
    for length in range(size):
        head = b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n" % length
        if len(head) + length == size:
            return head + b"x" * length, b"x" * length
    raise ValueError(size)


def hold(peer, on):
    """Keep partial segments back, so that what is written while held arrives together."""
    if hasattr(socket, "TCP_CORK"):
        peer.setsockopt(socket.IPPROTO_TCP, socket.TCP_CORK, on)


def request(peer):
    data = b""
    while not data.endswith(b"\r\n\r\n"):
        more = peer.recv(65536)
        if not more:
            break
        data += more
    return data


def together(listener, command, size):
    """Both responses are sent at once, before a second request exists."""
    first, body = response(size)
    client = subprocess.Popen([*command, str(listener.getsockname()[1]), "paths", "GET", "/1", "GET", "/2"],
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    with client, listener.accept()[0] as peer:
        peer.settimeout(10)
        assert request(peer).startswith(b"GET /1 ")
        # The last read of the first response and the extra one travel in one
        # segment. A client cannot finish the first before the second is there.
        cut = (size - 1) // READ * READ
        peer.sendall(first[:cut])
        hold(peer, 1)
        peer.sendall(first[cut:] + EXTRA)
        hold(peer, 0)
        # The client must close without another request. A reset is a close too.
        try:
            second = request(peer)
        except ConnectionResetError:
            second = b""
        if second:
            peer.shutdown(socket.SHUT_WR)
        output = client.communicate(timeout=10)[0]
    assert second == b"", f"{size} bytes: the client sent {second[:20]!r} over a response it had not asked for"
    assert output == b"200 %d\n" % len(body) + body and client.returncode == 1, (size, output[-60:], client.returncode)


def later(listener, command, kind, event):
    """The first exchange is over and the client idle when the peer acts."""
    client = subprocess.Popen([*command, "--reuse", str(listener.getsockname()[1]), kind],
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    with client, listener.accept()[0] as peer:
        peer.settimeout(10)
        assert request(peer).startswith(b"GET /1 ")
        peer.sendall(EMPTY)
        assert client.stdout.readline().strip() == b"204"
        if event == "extra bytes":
            peer.sendall(EXTRA)
        elif event == "end of stream":
            peer.shutdown(socket.SHUT_WR)
        client.stdin.write(b"\n")
        client.stdin.flush()
        try:
            second = request(peer)
        except ConnectionResetError:
            second = b""
        if second and event != "end of stream":
            peer.sendall(KINDS[kind])
        output = client.stdout.readline().strip()
    if event == "nothing":
        # Without this one, a client that never reuses a connection would pass.
        assert second.startswith(b"GET /2 ") and output == KINDS[kind].split()[1], (kind, second[:20], output)
    else:
        assert second == b"" and output == b"refused 0", (kind, event, second[:20], output)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O for socket assertions")
    for name in sys.argv[1:] or CLIENTS:
        for command in (CLIENTS[name], STREAMING[name]) if name == "rattle" else ():
            binary = Path(command[0])
            assert binary.read_bytes() == binary.with_suffix(".verdict").read_bytes()
        with socket.create_server(("127.0.0.1", 0)) as listener:
            listener.settimeout(10)
            for size in SIZES:
                together(listener, CLIENTS[name], size)
            for kind in KINDS:
                for event in EVENTS:
                    later(listener, STREAMING[name], kind, event)
        print(f"{name}: no second request after {len(SIZES)} sizes of response with an unasked successor, "
              f"nor after late bytes or an end of stream before a send, a pipeline and an upgrade", flush=True)
