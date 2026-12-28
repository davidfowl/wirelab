"""Bracket Date generation on one reused connection spanning two seconds."""
from argparse import ArgumentParser
from email.utils import formatdate
from hashlib import sha256
from pathlib import Path
from time import sleep, time_ns

from ..queue_full import Client, batch, hosted, request, require, response

NS = 10**9
PINS = ("3366db2affda45d7547f41518fbaaf8805ef978beed3ef3a0cec9229d5d78b93",
        "5e8d96d0905bde8f4bb67c15b94a7c7627dc59252b9e215b5c6f4c0d15cbf416")


def check(start, end, fields):
    require(0 <= end - start < 5 * NS, "invalid wall interval")
    values = fields.get_all("Date")
    require(values and len(values) == 1 and any(
        values[0] == formatdate(second, usegmt=True)
        for second in range(start // NS, end // NS + 1)), "Date outside exchange")


def trial(binary, digest, count):
    require(__debug__ and sha256(binary.read_bytes()).hexdigest() == digest, "binary")
    with hosted(binary, count, 512) as (proc, port), Client(port) as peer:
        body = b"clock"
        path = b"/clock"
        send = request(b"PUT", path, b"Content-Length: 5\r\n") + body
        get = request(b"GET", path)
        before = time_ns()
        peer.peer.sendall(send + get)
        for code, expected in ((201, b""), (200, body)):
            headers = response(peer.reader, code, expected)
            batch.keep(headers)
            check(before, time_ns(), headers)
        last = time_ns() // NS
        peer.peer.sendall(get[:1])
        sleep(1.01)
        before = time_ns()
        require(before // NS > last, "no clock transition")
        peer.peer.sendall(get[1:] + get)
        for _ in range(2):
            headers = response(peer.reader, 200, body)
            batch.keep(headers)
            check(before, time_ns(), headers)
        require(proc.poll() is None, "exit")
    require(sha256(binary.read_bytes()).hexdigest() == digest, "change")
    print(digest[:8], count, "watches, four dated replies")


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("stores", nargs=2, type=Path, metavar="STORE")
    args = parser.parse_args()
    for count in (1, 2, 4):
        for binary, digest in zip(args.stores, PINS, strict=True):
            trial(binary.resolve(), digest, count)
