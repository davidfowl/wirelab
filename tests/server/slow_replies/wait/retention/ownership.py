"""Keep the completion records separate from uninstrumented measurements."""
import argparse
from itertools import permutations
import os
from pathlib import Path
import socket
import sys

from .run import POLICIES, observe, scale


def capture(log, port):
    with socket.create_connection(("127.0.0.1", port), scale.TIMEOUT) as peer, peer.makefile("rb") as reader:
        peer.sendall(scale.request(b"GET", b"/__charge", b"Connection: close\r\n"))
        scale.receive(reader, 404, b"")
        assert reader.read(1) == b""
    # Read only the last group. Leave the shared file offset at the end.
    data = os.pread(log.fileno(), log.tell(), 0).splitlines()
    last, charged = data.pop().split()
    assert last == b"Q"
    records = []
    for line in reversed(data):
        kind, *fields = line.split()
        if kind == b"Q":
            break
        assert kind == b"D"
        records.append(list(map(int, fields)))
    return dict(events=records[::-1], remaining=int(charged))


def order():
    for n, policies in enumerate(permutations(POLICIES), 1):
        for name in policies:
            yield n, name


if __name__ == "__main__":
    if not __debug__ or sys.platform != "linux":
        sys.exit("requires Linux with assertions")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--short-return", action="store_true")
    args = parser.parse_args()
    root = args.directory.resolve()
    if args.short_return:
        observe(root / "traced-park-short", root / "load", "park", "6 MiB", "default", 1, capture)
        sys.exit(0)
    for n, name in order():
        observe(root / f"traced-{name}", root / "load", name, "6 MiB", "default", n, capture)
