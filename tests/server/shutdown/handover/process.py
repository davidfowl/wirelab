"""Run the handover traces on two Linux processes sharing one accept queue."""
from contextlib import ExitStack
from pathlib import Path
import signal
import socket
from time import monotonic, monotonic_ns, sleep

from bench.rollout.first_request.live import pending
from bench.rollout.overlap.run import Host, Peer, WAIT, timeout
from bench.rollout.receipts.replay import require


def check(shape, mode):
    binary = Path(__file__).resolve().parent / "bin/Release/net11.0/Handover.dll"
    apps = dict(o=binary, n=binary)
    interval = {"direct": 0, "overlap": 5000, "expiry": 100}[mode]
    with ExitStack() as stack:
        listener = stack.enter_context(socket.create_server(("127.0.0.1", 0)))
        listener.setblocking(False)
        address = listener.getsockname()
        a = Host(stack, apps, "o", listener)
        b = Host(stack, apps, "n", listener)
        a.expect("ready")
        b.expect("ready")
        first = Peer(stack, address)
        first.sock.sendall(b"GET /1 HTTP/1.1\r\nHost: a\r\nConnection: close\r\n")
        require(pending(listener) == 1, "first peer missing from the queue")
        a.send(f"{shape} {interval}")
        a.expect("go")
        limit = monotonic() + WAIT
        while pending(listener):
            require(monotonic() < limit, "old generation did not accept")
            sleep(.001)

        # The only slot is occupied. Neither child can take this GET yet.
        queued = Peer(stack, address)
        events = {1: [None] * 5}
        queued.send(3, events, monotonic_ns())
        require(pending(listener) == 1, "second peer missing from the queue")
        a.send("prepare" if interval else "stop")
        a.expect("preparing" if interval else "stopping")
        if mode != "overlap":
            # Hold B until A has returned without dispatching the partial head.
            require(a.finish("drained") == 0, "partial head dispatched")
            try:
                require(first.stream.read(1) == b"", "partial head got a reply")
            except ConnectionResetError:
                pass
        require(pending(listener) == 1, "old process took the queued peer")
        b.send(f"{shape} 0")
        b.expect("go")
        queued.read(3, "n", events)
        queued.close()
        if mode == "overlap":
            # B must finish on the queued connection before A gets the blank line.
            first.sock.sendall(b"\r\n")
            first.read(1, "o", events)
            # The first GET requested close. Observe the server FIN before
            # shutting down the client so its own FIN cannot cause a pass.
            require(first.stream.read(1) == b"", "old server did not end the response")
            require(a.finish("drained") == 1, "wrong old handler count")
        b.send("stop")
        b.expect("stopping")
        require(b.finish("drained") == 1, "wrong new handler count")
        require(pending(listener) == 0, "left a peer behind")
    print(shape, mode, "passed", flush=True)


if __name__ == "__main__":
    signal.signal(signal.SIGALRM, timeout)
    for shape in ("buffered", "streaming"):
        for mode in ("direct", "expiry", "overlap"):
            signal.alarm(3 * WAIT)
            try:
                check(shape, mode)
            finally:
                signal.alarm(0)
