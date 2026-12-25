"""Check public query routing when writes split percent-encoded triplets."""
import argparse
from pathlib import Path
import socket

from conformance.run import HOST, TIMEOUT, equal
from tests.interop import server
from tests.library.consumers import HELLO, request, response


def check(host):
    with socket.socket() as reserve:
        reserve.bind((HOST, 0))
        address = reserve.getsockname()
    with server([str(host), str(address[1])], address[1]):
        for size in (31, 32, 33, 63, 64, 65, 4095, 4096):
            target = b"/?" + b"a" * (size - 8) + b"%41%4f"
            wire = request(b"GET", target)
            next_request = request(b"GET", b"/photo", b"Connection: close\r\n")
            for offset in (1, 2, 4, 5):
                cut = wire.index(b"%41") + offset
                with socket.create_connection(address, TIMEOUT) as peer, peer.makefile("rb") as reader:
                    peer.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                    peer.sendall(wire[:cut])
                    peer.sendall(wire[cut:] + next_request)
                    response(reader, 200, HELLO)
                    fields = response(reader, 404, b"Not found")
                    equal(fields.get_all("Connection"), ["close"], "close")
                    equal(reader.read(1), b"", "EOF")
    print(host, "32 split writes with pipelined successor passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    if not __debug__:
        parser.error("enable assertions")
    for variant in ("baseline", "candidate"):
        check(args.output / variant)
