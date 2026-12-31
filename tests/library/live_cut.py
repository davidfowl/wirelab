"""The live example hosts reset a stream whose client stopped reading (#436).

People copy these hosts, so they should not leave the end of an abandoned event
stream in the kernel for minutes. Run `python tools/netns.py python -m
tests.library.live_cut` after building them. See spec/TEARDOWN.md, "What if we
give up on a reply?"."""
import socket
import sys
import time

from bench.live.__main__ import HOSTS, launch, port as free_port
from tests.library.cut_replies import gone
from tests.library.duplex import HOST, LAST, kernel, request

WRITE_MS = 1500


def subscribe(port):
    peer = socket.socket()
    # A small receive buffer, so the stream soon has nowhere to go.
    peer.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 8192)
    peer.settimeout(10)
    peer.connect((HOST, port))
    peer.sendall(request(b"GET", b"/events/padded"))
    return peer


def abandoned(port):
    """The write deadline passes while the client takes nothing."""
    with subscribe(port) as peer:
        mine, limit = peer.getsockname()[1], time.monotonic() + WRITE_MS / 1000
        held = 0
        while time.monotonic() < limit and not held:
            state = kernel(port, mine)
            held = state[1] if state else 0
            time.sleep(.01)
        assert held, "the stream never filled the client"
        # Now look at the end of it, long before the kernel gives up by itself.
        time.sleep(max(0, limit - time.monotonic()))
        return gone(port, peer, (kernel(port, mine) or (None, held))[1])


def finished(port):
    """A stream that the server finished arrives in full, though the client reads after the deadline."""
    with subscribe(port) as peer:
        time.sleep(WRITE_MS / 1000 + 1)
        held = kernel(port, peer.getsockname()[1])
        assert held and held[1], f"nothing waited in the kernel: {held}"
        got = bytearray()
        while not got.endswith(LAST):
            part = peer.recv(1 << 16)
            assert part, "the stream ended early"
            got += part
    assert got.count(b"data: ") == 3 and b"data: 2\n\n" in got, bytes(got[-80:])
    return f"{len(got)} bytes in full"


def run(name):
    # Port, slots, event period, poll timeout, grace, write limit and an optional event count.
    for case, more in (abandoned, []), (finished, ["3"]):
        port = free_port()
        command = [*HOSTS[name], *map(str, (port, 8, 1, 500, 1000, WRITE_MS)), *more]
        with launch(command, 20) as host:
            print(f"{name} {case.__name__}: {case(port)}", flush=True)
            out, _ = host.communicate(b"stop\n", timeout=20)
            assert out == b"stopped Drained\n" and host.returncode == 0, (out, host.returncode)


if __name__ == "__main__":
    if not __debug__:
        sys.exit("run without -O")
    for name in sys.argv[1:] or HOSTS:
        run(name)
