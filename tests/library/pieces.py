"""Blood and Rattle handlers that make a reply one piece at a time (#291).

The client may be slow between two pieces, and then the reply holds no worker.
See "What if a handler makes its reply as it goes?" in spec/CONNECTIONS.md."""
import socket
import sys
import time
from http.client import parse_headers

from tests.interop import server
from tests.library.consumers import request, response
from tests.library.shared_replies import PORT, content

# Both have 4 workers and end a connection after two requests.
PROGRAMS = {"blood": ["tests/library/blood/checks", "--pieces"], "rattle": ["src/rattle/bazel-bin/handler_checks", "--shared"]}
PIECE = 65536
# One piece, a full one, one byte more, and past the socket buffers.
SIZES = 1, PIECE, PIECE + 1, 5 << 20
# Together these are far past the 128 MiB that waiting replies may hold.
HUGE = 24 << 20


def path(case, size):
    return b"/pieces/%s/%d" % (case, size)


def connect(window=None):
    peer = socket.socket()
    if window:
        peer.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, window)
    peer.settimeout(10)
    peer.connect(("127.0.0.1", PORT))
    return peer


def chunks(reader, ending=b"\r\n"):
    """Decode a chunked reply and check that each piece is one chunk."""
    line = reader.readline()
    assert line.startswith(b"HTTP/1.1 200 "), line
    assert parse_headers(reader)["Transfer-Encoding"] == "chunked"
    data = bytearray()
    while size := int(reader.readline(), 16):
        assert len(data) % PIECE == 0, "a short chunk before the last"
        data += reader.read(size)
        assert reader.read(2) == b"\r\n"
    assert reader.read(len(ending)) == ending
    return bytes(data)


def whole(size):
    """With a length, HEAD, chunks, trailers and HTTP/1.0. A request behind each reply still works."""
    after = request(b"GET", path(b"send", 1))
    with connect() as peer, peer.makefile("rb") as reader:
        peer.sendall(request(b"HEAD", path(b"send", size)) + request(b"GET", path(b"send", size)))
        response(reader, 200, content(size), head=True)
        response(reader, 200, content(size))
    with connect() as peer, peer.makefile("rb") as reader:
        peer.sendall(request(b"GET", path(b"open", size)) + after)
        assert chunks(reader) == content(size)
        response(reader, 200, content(1))
    with connect() as peer, peer.makefile("rb") as reader:
        peer.sendall(request(b"GET", path(b"tail", size), b"TE: trailers\r\nConnection: TE\r\n") + after)
        assert chunks(reader, b"X-End: yes\r\n\r\n") == content(size)
        response(reader, 200, content(1))
    with connect() as peer, peer.makefile("rb") as reader:
        peer.sendall(b"GET %s HTTP/1.0\r\n\r\n" % path(b"open", size))
        assert reader.readline().startswith(b"HTTP/1.1 200 ")
        assert "Transfer-Encoding" not in parse_headers(reader)
        assert reader.read() == content(size)


def broken(case, size, name):
    """Nothing that looks like a whole reply when the handler cannot finish it."""
    with connect() as peer, peer.makefile("rb") as reader:
        peer.sendall(request(b"GET", path(case, size)) + request(b"GET", path(b"send", 1)))
        if case in (b"head", b"body", b"flow") or size <= PIECE and case in (b"less", b"more"):
            assert response(reader, 500, b"")["Connection"].lower() == "close"
            assert reader.read() == b"", (name, case)
            return
        assert reader.readline().startswith(b"HTTP/1.1 200 ")
        fields = parse_headers(reader)
        data = reader.read()
        if "Content-Length" in fields:
            # Too much content shows only after the declared length. Nothing may follow it.
            assert len(data) < size + (case == b"more") and data == content(len(data)), (name, case, len(data))
        else:
            assert data == b"10000\r\n%s\r\n" % content(PIECE), (name, case, len(data))


def crowd(clients=20):
    """Clients that stop reading hold no worker, and only one piece of memory each."""
    peers = [connect(4096) for _ in range(clients)]
    for index, peer in enumerate(peers):
        peer.sendall(request(b"GET", path(b"open" if index % 2 else b"send", HUGE)) + request(b"GET", path(b"send", 1)))
    time.sleep(.5)
    with connect() as fresh, fresh.makefile("rb") as reader:
        started = time.monotonic()
        fresh.sendall(request(b"GET", path(b"send", 1)))
        response(reader, 200, content(1))
        waited = time.monotonic() - started
    assert waited < 1, f"a new client waited {waited:.2f} s"
    # Some leave. The others read a little in turn, and then the rest.
    for peer in peers[::5]:
        peer.close()
    peers = [(index, peer) for index, peer in enumerate(peers) if index % 5]
    data = {index: bytearray() for index, _ in peers}
    for turn in range(40):
        for index, peer in peers:
            data[index] += peer.recv(1000 + 7919 * index)
    want = content(HUGE)
    for index, peer in peers:
        with peer:
            while part := peer.recv(1 << 20):
                data[index] += part
        got = bytes(data[index])
        head, _, body = got.partition(b"\r\n\r\n")
        body, _, last = body.rpartition(b"HTTP/1.1 200 ")
        assert last.endswith(b"\r\n\r\n\0"), "the request behind it got no reply"
        if index % 2:
            pieces = [b"10000\r\n%s\r\n" % want[at:at + PIECE] for at in range(0, HUGE, PIECE)]
            assert body == b"".join(pieces) + b"0\r\n\r\n", "bytes lost or repeated"
        else:
            assert body == want, "bytes lost or repeated"
    return waited


def check(name="blood", command=None):
    with server((command or PROGRAMS[name]) + [str(PORT)], PORT):
        for size in SIZES:
            whole(size)
        for case in (b"head", b"fail", b"none", b"less", b"more", b"body", *([b"flow"] if name == "blood" else [])):
            broken(case, 3 * PIECE, name)
        for case in (b"less", b"more"):
            broken(case, 10, name)
        waited = crowd()
    print(f"{name}: {len(SIZES)} sizes, failures, and a new client served in {waited * 1000:.0f} ms beside 20 slow ones", flush=True)


if __name__ == "__main__":
    if not __debug__:
        sys.exit("run without -O")
    for name in sys.argv[1:] or PROGRAMS:
        check(name)
