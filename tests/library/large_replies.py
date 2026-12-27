"""Workers that stay with a client between large replies lose nothing (#297).

Blood takes such a connection out of its shared poll set and must put it back.
Rattle does the same by other means. See spec/CONNECTIONS.md, "Who waits for a
quiet connection?"."""
import hashlib
import sys
import threading
import time

from tests.interop import server
from tests.library.quiet_connections import closed, descriptors
from tests.library.slow_replies import SMALL, STORES, WORKERS, connect, exchange, reply, request

LARGE = b"".join(hashlib.sha256(b"%d" % n).digest() for n in range(1 << 11))
# Shorter than a worker of Blood stays, and longer.
PAUSES = 0, .002, .02


def in_turn(process, port):
    """Clients that come back at once, soon or late, for either size."""
    before, faults = descriptors(process), []

    def client(number):
        try:
            with connect(port) as peer:
                for turn in range(60):
                    small = (turn + number) % 5 == 0
                    exchange(peer, b"GET", b"/small" if small else b"/large", 200, SMALL if small else LARGE)
                    time.sleep(PAUSES[(turn // 7 + number) % 3])
        except (AssertionError, OSError) as error:
            faults.append(f"client {number}: {type(error).__name__}: {error}")

    counts = 2, WORKERS // 2, 3 * WORKERS
    for count in counts:
        clients = [threading.Thread(target=client, args=(number,)) for number in range(count)]
        for one in clients:
            one.start()
        for one in clients:
            one.join()
        assert not faults, faults[0]
    limit = time.monotonic() + 2
    # A thread may keep what it opened once.
    while descriptors(process) > before + 2:
        assert time.monotonic() < limit, f"{descriptors(process) - before} descriptors left behind"
        time.sleep(.01)
    return f"{sum(counts)} clients"


def behind(process, port):
    """Requests sent with the one before, or split across a stay."""
    splits = range(1, 40, 6)
    for size in splits:
        with connect(port) as peer:
            peer.sendall(request(b"GET", b"/large") * 2 + request(b"GET", b"/small")[:size])
            with peer.makefile("rb") as reader:
                reply(reader, 200, LARGE)
                reply(reader, 200, LARGE)
                time.sleep(size % 3 * .004)
                peer.sendall(request(b"GET", b"/small")[size:])
                reply(reader, 200, SMALL)
    return f"{len(splits)} splits"


def room_for_others(process, port):
    """However many clients just had a large reply, a new one is served."""
    peers = [connect(port) for _ in range(3 * WORKERS)]
    slowest = 0
    for _ in range(20):
        for peer in peers:
            exchange(peer, b"GET", b"/large", 200, LARGE)
        with connect(port) as fresh:
            started = time.monotonic()
            exchange(fresh, b"GET", b"/small", 200, SMALL)
            slowest = max(slowest, time.monotonic() - started)
    for peer in peers:
        peer.close()
    assert slowest < 1, f"{slowest:.2f} s"
    return f"slowest {slowest * 1000:.0f} ms"


def deadline(process, port):
    """A client that says nothing more is closed as usual."""
    peers = [connect(port) for _ in range(WORKERS // 2)]
    for _ in range(4):
        for peer in peers:
            exchange(peer, b"GET", b"/large", 200, LARGE)
    started = time.monotonic()
    for peer in peers:
        assert closed(peer, 13), "data instead of an end"
    took = time.monotonic() - started
    assert 9 < took < 12, f"{took:.1f} s"
    return f"closed after {took:.1f} s"


def check(name, only=None):
    tests = [one for one in (in_turn, behind, room_for_others, deadline) if only in (None, one)]
    if not tests:
        return
    command, port = STORES[name]
    with server(command + [str(port)], port) as process:
        with connect(port) as peer:
            exchange(peer, b"PUT", b"/large", LARGE, 201, b"")
            exchange(peer, b"PUT", b"/small", SMALL, 201, b"")
        time.sleep(.3)
        for one in tests:
            print(f"{name} {one.__name__}: {one(process, port)}", flush=True)


if __name__ == "__main__":
    if not __debug__:
        sys.exit("run without -O")
    for name in sys.argv[1:] or STORES:
        check(name)
