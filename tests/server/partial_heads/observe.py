"""Synchronize each write with a native partial-head handoff."""
import argparse
import json
import os
from pathlib import Path
from select import select
import socket
from subprocess import PIPE
import sys

from .build import SIZE_POLICIES
from .run import END, GET, HELLO, PIECES, PIN, POLICIES, PORT, PREFIX, connect, digest, response, server

CASES = {
    "byte": tuple(bytes([b]) for b in PREFIX + b"x" * (256 - len(PREFIX))),
    "blocks": PIECES,
    "fields": (PREFIX, b"a" * 4096, b"b" * 2048, b"\r\nX-Second: ", b"c" * 4096, b"d" * 2048),
    "pipeline": (PREFIX[:1], PREFIX[1:], b"z" * 32),
}


# The same valid field, paused on either side of native size classes.
CUTS = (64, 65, 95, 96, 97, 127, 128, 129)
HEAD = PREFIX + b"x" * (max(CUTS) + 32 - len(PREFIX))
BOUNDARIES = {str(cut): (HEAD[:cut], *(bytes([b]) for b in HEAD[cut:])) for cut in CUTS}


def run(binary, policy, name, pieces):
    events = []
    with server([str(binary), str(PORT)], PORT, stderr=PIPE) as proc, connect(PORT) as peer:
        peer.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        with peer.makefile("rb") as reader:
            expected = b""
            for i, part in enumerate(pieces):
                if i == 0 and name == "pipeline":
                    peer.sendall(GET + part)
                    response(reader, 200, HELLO)
                else:
                    peer.sendall(part)
                if not select([proc.stderr], [], [], 3)[0]:
                    raise TimeoutError((policy, name, i))
                line = proc.stderr.readline()
                if not line:
                    raise RuntimeError((policy, name, i))
                fields = list(map(int, line.split()))
                expected += part
                assert fields[1] == len(expected)
                observed = proc.stderr.read(len(expected))
                if observed != expected:
                    raise ValueError((policy, name, i, "saved bytes differ"))
                events.append(fields)
            peer.sendall(END + b"body" + GET)
            response(reader, 200, b"body")
            response(reader, 200, HELLO)
            assert proc.poll() is None
    proc.stderr.close()
    row = dict(pin=PIN, binary=digest(binary), policy=policy, case=name, checked_bytes=len(expected),
               cpus=sorted(os.sched_getaffinity(0)), events=events)
    print(json.dumps(row, separators=(",", ":")), flush=True)


if __name__ == "__main__":
    if not __debug__:
        sys.exit("run with assertions")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    experiment = parser.add_mutually_exclusive_group()
    experiment.add_argument("--size", action="store_true")
    experiment.add_argument("--classes", action="store_true")
    args = parser.parse_args()
    policies = SIZE_POLICIES if args.size else POLICIES
    cases = CASES
    if args.classes:
        policies = ("bounded", "rounded")
        cases = BOUNDARIES
    for policy in policies:
        for case, pieces in cases.items():
            run(args.root.resolve() / "checked" / policy, policy, case, pieces)
