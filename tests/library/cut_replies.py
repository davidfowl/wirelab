"""A reply that the server gave up on leaves nothing in the kernel (#436).

An ordinary close sends what is left first, however long that takes. The client
here takes nothing more, so its share of the reply would stay for minutes. See
spec/TEARDOWN.md, "What if we give up on a reply?"."""
import errno
from io import BytesIO
import socket
import sys
import time

from tests.library import duplex
from tests.library.duplex import CHUNKED, HOST, LAST, SHORT_SECONDS, chunk, kernel, request

# The Linux Blood host supplies the reset operation for this listener.
LIBRARIES = ("csharp", "blood", "rattle")
# Blood starts a server in several ways, and each has to reset. The write and body modes use the plain one.
STOPS = {"blood": ("expire", "inherited", "addresses")}
# Far above the time a loaded machine needs, and far below the minutes that the kernel waits.
SOON = 5


def upload(port):
    peer = socket.socket()
    # A small receive buffer, so the echoed bytes soon have nowhere to go.
    peer.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 8192)
    peer.settimeout(duplex.ENDED_SECONDS)
    peer.connect((HOST, port))
    peer.sendall(request(b"POST", b"/echo", CHUNKED))
    return peer


def stuck(port, peer):
    """Send until the reply has nowhere to go. Return the unsent bytes, or None if this try shows nothing."""
    mine = peer.getsockname()[1]
    last = -1
    while True:
        try:
            peer.sendall(chunk(bytes(16000)))
        except ConnectionError:
            return None
        for _ in range(20):
            time.sleep(.004)
            state = kernel(port, mine)
            # On a busy machine the deadline can pass before we see that the reply is blocked.
            if not state:
                return None
            if state[2] == 0:
                break
        else:
            return None
        if state[1] == last:
            return last
        last = state[1]


def given_up(port, act=lambda: None):
    """The write deadline passes while the client takes nothing."""
    for _ in range(20):
        with upload(port) as peer:
            # Unread input would cause a reset by itself. Then this try shows nothing.
            if last := stuck(port, peer):
                act()
                return gone(port, peer, last)
    raise AssertionError("no try left a blocked reply with all input taken")


def gone(port, peer, last):
    mine = peer.getsockname()[1]
    start = time.monotonic()
    while kernel(port, mine):
        waited = time.monotonic() - start
        assert waited < SHORT_SECONDS + SOON, f"after {waited:.1f} s the kernel holds {kernel(port, mine)}"
        time.sleep(.02)
    waited = time.monotonic() - start
    code = peer.getsockopt(socket.SOL_SOCKET, socket.SO_ERROR)
    assert code == errno.ECONNRESET, f"the client was told {code}"
    return f"{last} unsent bytes gone after {waited:.2f} s"


def stopped(port):
    """The grace period of a stop ends first. Then the whole host is gone, and the kernel holds nothing."""
    def stop():
        with socket.create_connection((HOST, port), duplex.TIMEOUT) as other:
            other.sendall(request(b"GET", b"/stop"))
            while other.recv(1 << 16):
                pass
    return given_up(port, stop)


def complete(port):
    """A reply that was handed over in full arrives, though the client reads it after the deadline."""
    # More than the client's kernel takes in, so the end of it waits in the server's.
    data = bytes(range(256)) * 200
    with upload(port) as peer:
        peer.sendall(chunk(data) + LAST)
        peer.shutdown(socket.SHUT_WR)
        time.sleep(2 * SHORT_SECONDS)
        held = kernel(port, peer.getsockname()[1])
        assert held and held[1], f"nothing waited in the kernel: {held}"
        got = bytearray()
        while part := peer.recv(1 << 16):
            got += part
    assert got.count(b"HTTP/1.1 200") == 1 and got.endswith(LAST) and len(got) > len(data), bytes(got[:200])
    # The echo can split a single upload chunk across several reads.
    reader = BytesIO(got)
    duplex.chunked_head(reader)
    echoed = bytearray()
    while size := int(reader.readline(), 16):
        echoed += reader.read(size)
        assert reader.read(2) == b"\r\n"
    assert reader.read() == b"\r\n"
    assert echoed == data + b"end:0", "echo data or trailer count changed"
    return f"{len(got)} bytes, then an ordinary end"


def run(library):
    with duplex.host(library, "write") as port:
        for case in (given_up, complete):
            print(f"{library} {case.__name__}: {case(port)}", flush=True)
    for mode in STOPS.get(library, ("expire",)):
        with duplex.host(library, mode) as port:
            print(f"{library} stopped, {mode}: {stopped(port)}", flush=True)


if __name__ == "__main__":
    if not __debug__:
        sys.exit("run without -O")
    for name in sys.argv[1:] or LIBRARIES:
        run(name)
