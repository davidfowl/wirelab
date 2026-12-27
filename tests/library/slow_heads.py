"""A slow request head does not keep a Blood or Rattle worker (#291).

Each listener has 8 workers. See spec/CONNECTIONS.md, "Who waits for a quiet
connection?"."""
import socket
import sys
import time

from tests.interop import server
from tests.library.consumers import EXAMPLES, HELLO, response
from tests.library.idle_slots import SLOTS
from tests.library.quiet_connections import GET, HEAD_SECONDS, close, closed, connect, get

WORKERS = SLOTS["rattle"]
# Long enough for a worker to give the connection back.
PARTED = .3
HEAD = (b"POST /echo?a=b HTTP/1.1\r\nHost: local\r\nX-Empty:\r\nCookie: a=b; c=\"d\"\r\n"
        b"Content-Length: 5\r\n\r\nhello")
# A slow body still keeps a worker.
WHOLE = b"GET / HTTP/1.1\r\nHost: local\r\nX-Empty:\r\nCookie: a=b; c=\"d\"\r\n\r\n"


def half(port):
    """Far more unfinished heads than workers."""
    started = time.monotonic()
    slow = [connect(port) for _ in range(20 * WORKERS)]
    for index, peer in enumerate(slow):
        peer.sendall(GET[:1 + index % (len(GET) - 1)])
    fresh = connect(port)
    get(fresh, 2)
    waited = time.monotonic() - started
    time.sleep(PARTED)
    get(fresh, 2)
    for index, peer in enumerate(slow):
        peer.sendall(GET[1 + index % (len(GET) - 1):] + GET)
    for peer in slow:
        with peer.makefile("rb") as reader:
            response(reader, 200, HELLO)
            response(reader, 200, HELLO)
    close([*slow, fresh])
    return f"{len(slow)} unfinished heads, a new client served {waited * 1000:.0f} ms after the first"


def splits(port):
    """Every split of a request, with a pipelined one behind it."""
    whole, peers = HEAD + GET, []
    for first in range(1, len(whole)):
        peer = connect(port)
        peer.sendall(whole[:first])
        peers.append((peer, first))
    time.sleep(PARTED)
    middle = []
    for peer, first in peers:
        # A second pause, a third of the way on.
        second = first + max(1, (len(whole) - first) // 3)
        peer.sendall(whole[first:second])
        middle.append((peer, second))
    time.sleep(PARTED)
    for peer, second in middle:
        peer.sendall(whole[second:])
    for peer, second in middle:
        peer.settimeout(5)
        with peer.makefile("rb") as reader:
            response(reader, 200, b"hello")
            response(reader, 200, HELLO)
    close(peer for peer, _ in peers)
    return f"{len(peers)} splits"


def trickle(port):
    """Many clients that send one byte at a time, and one that does not."""
    slow = [connect(port) for _ in range(4 * WORKERS)]
    fresh, worst = connect(port), 0
    for index in range(len(WHOLE)):
        for peer in slow:
            peer.sendall(WHOLE[index:index + 1])
        started = time.monotonic()
        get(fresh, 2)
        worst = max(worst, time.monotonic() - started)
        if index % 90 == 89:
            fresh.close()
            fresh = connect(port)
        time.sleep(.005)
    for peer in slow:
        with peer.makefile("rb") as reader:
            response(reader, 200, HELLO)
    close([*slow, fresh])
    assert worst < 1, f"a prompt client waited {worst:.2f} s"
    return f"{len(slow)} clients, a prompt one waited at most {worst * 1000:.0f} ms"


def deadline(port):
    """Bytes do not move the deadline."""
    peers = [connect(port) for _ in range(2 * WORKERS)]
    began = time.monotonic()
    for peer in peers:
        peer.sendall(b"GET / HTTP/1.1\r\nHost: local\r\nX: ")
    try:
        while time.monotonic() - began < HEAD_SECONDS + 3:
            time.sleep(.5)
            for peer in peers:
                peer.sendall(b"a" if time.monotonic() - began < HEAD_SECONDS - 3 else b"\r\nX: ")
    except OSError:
        pass
    waited = time.monotonic() - began
    for peer in peers:
        try:
            assert closed(peer, 2), "bytes nobody asked for"
        except ConnectionResetError:
            pass
    assert HEAD_SECONDS - .2 < waited < HEAD_SECONDS + 1.6, f"ended after {waited:.2f} s"
    close(peers)
    return f"ended within {waited:.1f} s"


def refusals(port):
    """A fault gets its answer at once, also after a pause."""
    cases = [(b"GET / HTTP/1.1\r\nHo", b"\0", b"400"), (b"GET / HTTP/1.1\r\nHost: a\r", b"x", b"400"),
             (b"GET /", b"a" * 9000, b"414"), (b"GET / HTTP/1.1\r\nHost: a\r\nX: ", b"a" * 9000, b"400"),
             (b"GET / HTTP/1.1\r\nHost: a\r\nHost", b": b\r\n", b"400"), (b"\r\n", b"\r\n", b"400"),
             (b"GET / HTTP/1.1\r\nHost: a\r\n" + b"X: b\r\n" * 99, b"X: b\r\n", b"431"),
             (b"GET / HT", None, b"400")]
    for first, rest, status in cases:
        peer = connect(port)
        peer.sendall(first)
        time.sleep(PARTED)
        if rest is None:
            peer.shutdown(socket.SHUT_WR)
        else:
            peer.sendall(rest)
        with peer.makefile("rb") as reader:
            started = time.monotonic()
            line = reader.readline()
            assert line.startswith(b"HTTP/1.1 " + status), (first[:40], line)
            assert time.monotonic() - started < 1, "slow refusal"
        peer.close()
    return f"{len(cases)} faults answered"


def check(name, only=None):
    tests = [one for one in (half, splits, trickle, refusals, deadline) if only in (None, one)]
    command, port = EXAMPLES[name]
    if tests:
        with server(command + [str(port)], port):
            for one in tests:
                print(f"{name} {one.__name__}: {one(port)}", flush=True)


if __name__ == "__main__":
    if not __debug__:
        sys.exit("run without -O")
    for name in sys.argv[1:] or ("blood", "rattle"):
        check(name)
