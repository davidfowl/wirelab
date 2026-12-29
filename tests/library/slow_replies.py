"""A client that reads slowly does not keep a worker in Blood or Rattle (#291).

The store has 8 workers. See spec/CONNECTIONS.md, "What if the client
reads slowly?"."""
import hashlib
import socket
import sys
import time

from tests.interop import server
from tests.library.idle_slots import SLOTS

STORES = {"blood": (["comparison/boundary/blood/store"], 18108), "rattle": (["src/rattle/bazel-bin/store"], 18107)}
WORKERS = SLOTS["rattle"]
PARTED = .3
# Larger than both socket buffers together, so the server cannot finish early.
LARGE = b"".join(hashlib.sha256(b"%d" % n).digest() for n in range(6 << 15))
SMALL = b"small"
# How many whole replies the memory limit has room for.
FIT = (128 << 20) // len(LARGE)


def connect(port, window=None):
    peer = socket.socket()
    if window:
        peer.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, window)
    peer.settimeout(10)
    peer.connect(("127.0.0.1", port))
    return peer


def request(method, path, body=b"", more=b""):
    length = b"Content-Length: %d\r\n" % len(body) if method == b"PUT" else b""
    return b"%s %s HTTP/1.1\r\nHost: local\r\n%s%s\r\n%s" % (method, path, length, more, body)


def reply(reader, status, body):
    line = reader.readline()
    assert line.startswith(b"HTTP/1.1 %d " % status), line
    size = 0
    while (line := reader.readline()) != b"\r\n":
        assert line, "the head ended early"
        name, _, value = line.partition(b":")
        if name.lower() == b"content-length":
            size = int(value)
    data = reader.read(size)
    assert data == body, f"{len(data)} of {len(body)} bytes, or others"


def exchange(peer, *args):
    status, body = args[-2:]
    peer.sendall(request(*args[:-2]))
    with peer.makefile("rb") as reader:
        reply(reader, status, body)


def stalled(port, count):
    peers = [connect(port, 4096) for _ in range(count)]
    for peer in peers:
        # A second request waits behind the reply and must not disturb it.
        peer.sendall(request(b"GET", b"/large") + request(b"GET", b"/small"))
    time.sleep(PARTED)
    return peers


def finish(peers):
    for peer in peers:
        with peer.makefile("rb") as reader:
            reply(reader, 200, LARGE)
            reply(reader, 200, SMALL)
        peer.close()


def stall(port):
    """More clients that do not read than there are workers."""
    peers = stalled(port, 5 * WORKERS // 2)
    with connect(port) as fresh:
        started = time.monotonic()
        exchange(fresh, b"GET", b"/small", 200, SMALL)
        waited = time.monotonic() - started
    assert waited < 1, f"{waited:.2f} s"
    finish(peers)
    return f"{len(peers)} stalled replies, a new client served in {waited * 1000:.0f} ms"


def sips(port):
    """Clients that read a little at a time get every byte."""
    peers = stalled(port, 2 * WORKERS)
    got = [bytearray() for _ in peers]
    for turn in range(60):
        for index, peer in enumerate(peers):
            got[index] += peer.recv(1000 + 7919 * index)
        time.sleep(.005)
    with connect(port) as fresh:
        exchange(fresh, b"GET", b"/small", 200, SMALL)
    for index, peer in enumerate(peers):
        while not got[index].endswith(SMALL):
            data = peer.recv(1 << 20)
            assert data, "ended early"
            got[index] += data
        whole = bytes(got[index])
        assert whole.count(LARGE) == 1 and whole.count(b"HTTP/1.1 200") == 2, "bytes lost or repeated"
        peer.close()
    return f"{len(peers)} clients"


def replaced(port):
    """A reply that waits keeps the value it began with."""
    after = LARGE[::-1]
    peers = stalled(port, 2 * WORKERS)
    with connect(port) as fresh:
        for body in (after, LARGE, after):
            exchange(fresh, b"PUT", b"/large", body, 204, b"")
        exchange(fresh, b"GET", b"/large", 200, after)
        finish(peers)
        exchange(fresh, b"PUT", b"/large", LARGE, 204, b"")
    return f"{len(peers)} replies through three replacements"


def leave(port):
    """Clients that vanish while they are waited for."""
    for _ in range(3):
        for index, peer in enumerate(stalled(port, 2 * WORKERS)):
            if index % 2:
                peer.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, b"\1\0\0\0\0\0\0\0")
            peer.close()
    with connect(port) as fresh:
        exchange(fresh, b"GET", b"/small", 200, SMALL)
    finish(stalled(port, WORKERS))
    return "none left a mark"


def crowd(port, resets=False):
    """Past the memory limit the oldest replies make room, and no more of them than needed (#396).

    A server that `resets` tells their clients so (#436)."""
    # A burst can fill the room that ending too many made in the one before. So the first starts
    # with the memory just full, where every reply too many stays missing.
    notes = []
    for before in (FIT, 100 - WORKERS):
        # The last ones come after the others were served in whatever order, one for each worker.
        peers = stalled(port, before) + stalled(port, WORKERS)
        with connect(port) as fresh:
            fresh.settimeout(2)
            exchange(fresh, b"GET", b"/small", 200, SMALL)
        # The newest ones are safe. How many fit depends on the socket buffers.
        finish(peers[-WORKERS:])
        whole = WORKERS
        for peer in peers[:-WORKERS]:
            try:
                finish([peer])
                whole += 1
            except (AssertionError, OSError) as error:
                peer.close()
                assert not resets or isinstance(error, ConnectionResetError), f"an ordinary end: {error}"
        assert FIT <= whole < len(peers), f"{whole} of {len(peers)} replies, {FIT} fit"
        notes.append(f"{whole} of {len(peers)}")
    return f"{' and '.join(notes)} replies of {len(LARGE) >> 20} MiB"


def many(port):
    """The memory of finished replies is free for the next ones."""
    for _ in range(5):
        finish(stalled(port, 2 * WORKERS))
    peers = stalled(port, 2 * WORKERS)
    with connect(port) as fresh:
        fresh.settimeout(2)
        exchange(fresh, b"GET", b"/small", 200, SMALL)
    finish(peers)
    return f"{12 * WORKERS} replies in turn"


def check(name, only=None):
    command, port = STORES[name]
    tests = [one for one in (stall, sips, replaced, leave, many, crowd) if only in (None, one)]
    if tests:
        with server(command + [str(port)], port):
            with connect(port) as peer:
                exchange(peer, b"PUT", b"/large", LARGE, 201, b"")
                exchange(peer, b"PUT", b"/small", SMALL, 201, b"")
            for one in tests:
                more = {"resets": True} if one is crowd and name == "rattle" else {}
                print(f"{name} {one.__name__}: {one(port, **more)}", flush=True)


if __name__ == "__main__":
    if not __debug__:
        sys.exit("run without -O")
    for name in sys.argv[1:] or STORES:
        check(name)
