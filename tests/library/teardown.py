"""RFC 9112 §9.6. Close after the first reply even with unread input."""
from contextlib import ExitStack
import socket
import sys
import time

from tests.interop import server
from tests.library.consumers import EXAMPLES, request
from tests.library.isolation import FINAL, connect, finish


def check(name):
    command, port = EXAMPLES[name]
    address = ("127.0.0.1", port)
    # Keep the tail larger than one read-ahead buffer but within the local
    # discard budget. Neither the second request nor its body can be served.
    successor = request(b"POST", b"/echo", b"Content-Length: 32768\r\n") + bytes(range(256)) * 128
    tails = [b"", FINAL, successor]
    # Rattle still stops after 64 KiB (#51).
    if name != "rattle":
        tails.append(bytes(1 << 20))
    with server(command + [str(port)], port):
        for tail in tails:
            for _ in range(4):
                with ExitStack() as stack:
                    peer, reader = connect(stack, address)
                    peer.sendall(FINAL + tail)
                    finish(reader)
            print(name, len(tail), "late bytes, 4 single responses followed by EOF", flush=True)
        # The wait is 100 ms. A client that never stops must not extend it.
        with socket.create_connection(address, 5) as peer:
            peer.sendall(FINAL)
            start = time.monotonic()
            try:
                while time.monotonic() - start < 5:
                    peer.sendall(bytes(65536))
            except OSError:
                pass
            took = time.monotonic() - start
            assert took < 2, f"{name} read for {took:.1f} s"
        print(name, "cut off a client that kept sending", flush=True)


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("run without -O")
    for name in sys.argv[1:] or EXAMPLES:
        check(name)
