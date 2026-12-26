"""Check the stock and deferred readers on original loopback connections."""
import argparse
import os
from pathlib import Path
import select
import socket
import time

from bench.library import exchange
from ..capacity.run import child, sample
from ..run import TIMEOUT, answer

GET = b"GET / HTTP/1.1\r\nHost: localhost\r\n\r\n"
BODY = bytes(range(3))


def check(dll):
    with child(sorted(os.sched_getaffinity(0)), "dotnet", dll, str(len(BODY))) as server:
        address = ("127.0.0.1", int(answer(server)))
        with socket.create_connection(address, TIMEOUT) as peer, peer.makefile("rb") as reader:
            before = int(time.time())
            peer.sendall(GET[:1])
            # Split the client writes. TCP may still coalesce them.
            if select.select([peer], [], [], .025)[0]:
                raise ValueError("reply or EOF after only one request byte")
            peer.sendall(GET[1:])
            exchange(reader, "C#", before, False, BODY)
            sample(server, 1)

            # Request two must finish with only the G of request three.
            # The suffix must then survive the boundary with request four.
            before = int(time.time())
            peer.sendall(GET + GET[:1])
            exchange(reader, "C#", before, False, BODY)
            sample(server, 2)
            peer.sendall(GET[1:] + GET)
            peer.shutdown(socket.SHUT_WR)
            for _ in range(2):
                exchange(reader, "C#", before, False, BODY)
            if reader.read(1):
                raise ValueError("unexpected bytes after the fourth reply")
            sample(server, 4)
        server.stdin.close()  # The probe requires a clean drain before exit.


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    args = parser.parse_args()
    if not __debug__:
        parser.error("reply checks require assertions")
    for kind in ("stock", "wait"):
        check(args.work / kind / "publish/Probe.dll")
        print(kind, "four checked GETs on one connection, EOF and drain passed")
