"""Hold each valid prefix until the listener has saved its exact bytes."""
import argparse
import json
from pathlib import Path
from select import select
import socket
from subprocess import PIPE
import sys

from ..run import GET, HELLO, PORT, connect, response, server
from .timing import SHORT, parse, digest

FIRST = b"GET / HTTP/1.1\r\nHost: example.org\r\n"
FIELD = b"X: " + b"x"*8189
# A tuple of successive heads. Each inner tuple contains the cuts for
# one head. Put the next head's first bytes in the previous final write.
CASES = {
    "line": ((FIRST + b"X: ", *(b"a" for _ in range(1024))),),
    "bytes": (tuple(bytes([v]) for v in FIRST + b"A: one\r\nB: two\r"),),
    "limit": ((FIRST, FIELD[:4096], FIELD[4096:], b"\r", b"\nZ: ", b"z"),),
    "pipeline": ((FIRST + b"X: end", b"s"), (b"G", FIRST[1:] + b"X: next", b"\r", b"\nY: z")),
}
VARIANTS = ("copy", "cursor", "forget")


def receive(proc, expected):
    if not select([proc.stderr], [], [], 3)[0]:
        raise TimeoutError("no suspension")
    line = proc.stderr.readline()
    if not line:
        raise ValueError("missing event")
    event = list(map(int, line.split()))
    if event[2] != len(expected) or proc.stderr.read(len(expected)) != expected:
        raise ValueError("wrong saved prefix")
    return event


def trial(root, variant, name, heads, pins):
    binary = root / "checked" / variant
    pin = pins["copy" if variant == "copy" else "cursor"]
    events = []
    with server([str(binary), str(PORT)], PORT, stderr=PIPE) as proc, connect(PORT) as peer:
        peer.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        with peer.makefile("rb") as reader:
            end = b""
            for parts in heads:
                prefix = b""
                for part in parts:
                    peer.sendall(end + part)
                    if end:
                        response(reader, 200, HELLO)
                        end = b""
                    prefix += part
                    events.append(receive(proc, prefix))
                end = b"\n\r\n" if prefix.endswith(b"\r") else b"\r\n\r\n"
            peer.sendall(end + GET)
            response(reader, 200, HELLO)
            response(reader, 200, HELLO)
            assert proc.poll() is None
    proc.stderr.close()
    print(json.dumps(dict(pin=pin, binary=digest(binary), variant=variant, case=name,
                          replies=len(heads)+1, events=events), separators=(",", ":")), flush=True)


if __name__ == "__main__":
    if not __debug__:
        sys.exit("run with assertions")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    args = parse(parser)
    for variant in (VARIANTS[:2] if args.pins == SHORT else VARIANTS):
        for name, heads in CASES.items():
            trial(args.root.resolve(), variant, name, heads, args.pins)
