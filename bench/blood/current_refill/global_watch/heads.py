"""Check ordered pipelining and fragmentation around a new receive size."""
from argparse import ArgumentParser
from hashlib import sha256
from pathlib import Path
import socket
from time import sleep

from ..queue_full import Client, batch, hosted, request, require, response


def padded(size):
    head = request(b"GET", b"/small", b"X-Pad: \r\n")
    return head.replace(b"Pad: ", b"Pad: " + b"a" * (size - len(head)))


def check(binary, pin, count):
    require(__debug__ and sha256(binary.read_bytes()).hexdigest() == pin, "check binary")
    data = [(b"/small", b"A"), (b"/large", bytes(range(256))*256)]
    with hosted(binary, count, 512) as (proc, port), Client(port) as c:
        for target, body in data:
            fields = b"Content-Length: %d\r\n" % len(body)
            c.peer.sendall(request(b"PUT", target, fields) + body)
            batch.keep(response(c.reader, 201, b""))
        cases = 0
        for size in (511, 512, 513, 4096):
            head = padded(size)
            require(len(head) == size, "head size")
            pair = head + request(b"GET", b"/large")
            for split in (0, 1, 510, 511, 512, 513, size-1):
                if split:
                    c.peer.sendall(pair[:split])
                    sleep(.01)
                c.peer.sendall(pair[split:])
                for _, body in data:
                    batch.keep(response(c.reader, 200, body))
                cases += 1
        c.peer.sendall(padded(513))
        c.peer.shutdown(socket.SHUT_WR)
        response(c.reader, 200, data[0][1])
        require(c.reader.read(1) == b"", "missing EOF")
        require(proc.poll() is None, "unexpected exit")
        print(count, cases, "ordered pairs", 2*cases+3, "checked replies")


if __name__ == "__main__":
    p = ArgumentParser(description=__doc__)
    p.add_argument("binary", type=Path)
    p.add_argument("--sha256", required=True)
    args = p.parse_args()
    for count in (1, 2, 4):
        check(args.binary.resolve(), args.sha256, count)
