"""A slow request body does not keep a worker in Blood or Rattle (#291).

The store holds bodies in memory and has 8 workers. See spec/CONNECTIONS.md,
"What if the request itself is slow?"."""
import socket
import sys
import time

from tests.interop import server
from tests.library.consumers import EXAMPLES, HELLO, response
from tests.library.idle_slots import SLOTS
from tests.library.quiet_connections import GET, close, connect, get

WORKERS = SLOTS["rattle"]
PARTED = .3
FIXED = b"POST /echo HTTP/1.1\r\nHost: local\r\nContent-Length: 11\r\n\r\nhello world"
CHUNKED = (b"POST /echo HTTP/1.1\r\nHost: local\r\nTransfer-Encoding: chunked\r\nTrailer: X-End\r\n\r\n"
           b"5\r\nhello\r\n6\r\n world\r\n0\r\nX-End: yes\r\nX-More: b\r\n\r\n")
BODY = b"hello world"
# Each chunked upload reserves 16 MiB of a budget of 128 MiB.
CHUNKED_AT_ONCE = 8


def half(port):
    """Far more unfinished bodies than workers."""
    peers = []
    started = time.monotonic()
    for index in range(20 * WORKERS):
        whole = CHUNKED if index < CHUNKED_AT_ONCE - 1 else FIXED
        start = whole.index(b"\r\n\r\n") + 4
        cut = start + index % (len(whole) - start)
        peer = connect(port)
        peer.sendall(whole[:cut])
        peers.append((peer, whole[cut:]))
    fresh = connect(port)
    get(fresh, 2)
    waited = time.monotonic() - started
    time.sleep(PARTED)
    get(fresh, 2)
    for peer, rest in peers:
        peer.sendall(rest + GET)
    for peer, _ in peers:
        with peer.makefile("rb") as reader:
            response(reader, 200, BODY)
            response(reader, 200, HELLO)
    close([fresh, *(peer for peer, _ in peers)])
    return f"{len(peers)} unfinished bodies, a new client served {waited * 1000:.0f} ms after the first"


def split(port, whole, cuts):
    peers = [(connect(port), first) for first in cuts]
    for peer, first in peers:
        peer.sendall(whole[:first])
    for divide in (3, 2, 1):
        time.sleep(PARTED / 2)
        later = []
        for peer, sent in peers:
            # Three more parts, or fewer near the end.
            end = min(len(whole), sent + max(1, (len(whole) - sent) // divide))
            peer.sendall(whole[sent:end])
            later.append((peer, end))
        peers = later
    for peer, sent in peers:
        assert sent == len(whole)
        with peer.makefile("rb") as reader:
            response(reader, 200, BODY)
            response(reader, 200, HELLO)
    close(peer for peer, _ in peers)


def splits(port):
    """Every split of two uploads, with a pipelined request behind each."""
    split(port, FIXED + GET, range(1, len(FIXED + GET)))
    whole = CHUNKED + GET
    for start in range(1, len(whole), CHUNKED_AT_ONCE):
        split(port, whole, range(start, min(len(whole), start + CHUNKED_AT_ONCE)))
    return f"{len(FIXED + GET) + len(whole) - 2} splits"


def large(port):
    """Pauses in bodies that go past the reader's buffer."""
    body = bytes(range(251)) * 800
    for chunked in (False, True):
        if chunked:
            sizes = (1, 8191, 8192, 8193, 70000, len(body) - 94577)
            parts, at = [], 0
            for size in sizes:
                parts.append(b"%x\r\n%s\r\n" % (size, body[at:at + size]))
                at += size
            whole = CHUNKED[:CHUNKED.index(b"\r\n\r\n") + 4] + b"".join(parts) + b"0\r\n\r\n"
        else:
            whole = FIXED[:-11].replace(b" 11\r", b" %d\r" % len(body)) + body
        whole += GET
        peers = [connect(port) for _ in range(CHUNKED_AT_ONCE - 1)]
        steps = [7919 * (index + 2) for index in range(len(peers))]
        for at in range(0, len(whole) // min(steps) + 1):
            for peer, step in zip(peers, steps):
                peer.sendall(whole[at * step:(at + 1) * step])
            time.sleep(.12 if at % 4 == 0 else .001)
        for peer in peers:
            with peer.makefile("rb") as reader:
                response(reader, 200, body)
                response(reader, 200, HELLO)
        close(peers)
    return f"{2 * len(peers)} uploads of {len(body)} bytes"


def budget(port):
    """Uploads without a worker still hold their share, and return it."""
    head = CHUNKED[:CHUNKED.index(b"\r\n\r\n") + 4]
    for _ in range(3):
        peers = [connect(port) for _ in range(CHUNKED_AT_ONCE + 1)]
        for peer in peers[:-1]:
            peer.sendall(head)
        time.sleep(PARTED)
        peers[-1].sendall(head)
        with peers[-1].makefile("rb") as reader:
            assert reader.readline().startswith(b"HTTP/1.1 503 ")
        with connect(port) as other:
            get(other, 2)
        for index, peer in enumerate(peers[:-1]):
            # Half of them finish. The others give up.
            if index % 2:
                peer.sendall(CHUNKED[len(head):])
                with peer.makefile("rb") as reader:
                    response(reader, 200, BODY)
        close(peers)
        time.sleep(PARTED)
    return f"{CHUNKED_AT_ONCE} at once, three times over"


def trickle(port):
    """Many uploads one byte at a time, and one prompt client."""
    slow = [connect(port) for _ in range(4 * WORKERS)]
    fresh, worst = connect(port), 0
    for index in range(len(CHUNKED)):
        for number, peer in enumerate(slow):
            peer.sendall((CHUNKED if number < CHUNKED_AT_ONCE - 1 else FIXED)[index:index + 1])
        started = time.monotonic()
        get(fresh, 2)
        worst = max(worst, time.monotonic() - started)
        if index % 90 == 89:
            fresh.close()
            fresh = connect(port)
        time.sleep(.005)
    for peer in slow:
        with peer.makefile("rb") as reader:
            response(reader, 200, BODY)
    close([*slow, fresh])
    assert worst < 1, f"a prompt client waited {worst:.2f} s"
    return f"{len(slow)} clients, a prompt one waited at most {worst * 1000:.0f} ms"


def refusals(port):
    """A fault gets its answer at once, also after a pause."""
    head = b"POST /echo HTTP/1.1\r\nHost: a\r\nTransfer-Encoding: chunked\r\n\r\n"
    cases = [(head + b"5", b"x\r\n", b"400"), (head + b"5\r\nhello", b"x", b"400"), (head + b"5\r\nhello\r", b"x", b"400"),
             (head + b"5\r", b"\0", b"400"), (head + b"0\r\nX", b"\0", b"400"), (head + b"0\r\n", b"Host: b\r\n", b"400"),
             (head + b"f", b"ffffff\r\n", b"413"), (head + b"0\r\n" + b"X: b\r\n" * 99, b"X: b\r\n" * 2, b"431"),
             (head + b"5\r\nhel", None, b"400"), (FIXED[:-3], None, b"400")]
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
            assert line.startswith(b"HTTP/1.1 " + status), (first[-20:], rest, line)
            assert time.monotonic() - started < 1, "slow refusal"
        peer.close()
    return f"{len(cases)} faults answered"


def expected(port):
    """100 Continue is sent once, however often the body pauses."""
    peer = connect(port)
    peer.sendall(FIXED[:-11].replace(b"\r\n\r\n", b"\r\nExpect: 100-continue\r\n\r\n"))
    with peer.makefile("rb") as reader:
        assert reader.readline() == b"HTTP/1.1 100 Continue\r\n"
        assert reader.readline() == b"\r\n"
        for part in (b"hello", b" wor", b"ld"):
            time.sleep(PARTED)
            peer.sendall(part)
        response(reader, 200, BODY)
    peer.close()
    return "one interim response"


def check(name, only=None):
    tests = [one for one in (half, splits, large, budget, trickle, refusals, expected) if only in (None, one)]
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
