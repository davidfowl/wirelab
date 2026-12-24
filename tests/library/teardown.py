"""RFC 9112 §9.6. Close after the first reply even with unread input."""
from contextlib import ExitStack
import sys

from tests.interop import server
from tests.library.consumers import EXAMPLES, request
from tests.library.isolation import FINAL, connect, finish


def check(name):
    command, port = EXAMPLES[name]
    address = ("127.0.0.1", port)
    # Keep the tail larger than one read-ahead buffer but within the local
    # discard budget. Neither the second request nor its body can be served.
    successor = request(b"POST", b"/echo", b"Content-Length: 32768\r\n") + bytes(range(256)) * 128
    with server(command + [str(port)], port):
        for tail in (b"", FINAL, successor):
            for _ in range(4):
                with ExitStack() as stack:
                    peer, reader = connect(stack, address)
                    peer.sendall(FINAL + tail)
                    finish(reader)
            print(name, len(tail), "late bytes, 4 single responses followed by EOF", flush=True)


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("run without -O")
    for name in sys.argv[1:] or EXAMPLES:
        check(name)
