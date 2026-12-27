"""Stop before and at each boundary, then require exact progress and ordered replies."""
from argparse import ArgumentParser
from itertools import product
import json
from pathlib import Path
from subprocess import PIPE
import sys

from tests.library import slow_heads
from tests.server.partial_heads.cursor import observe
from ..packed.run import require
from .build import ARMS

HEAD = b"POST /echo HTTP/1.1\r\nHost: example.org\r\nContent-Length: 3\r\nX: "
SCHEDULE = tuple(product((2048, 4096, 8192), (1, 17)))


def trace(root, arm, reverse):
    binary = root / "checked" / arm
    build = observe.digest(binary)
    with observe.server([str(binary), str(observe.PORT)], observe.PORT, stderr=PIPE) as proc:
        for size, extra in SCHEDULE[::-1] if reverse else SCHEDULE:
            with observe.connect(observe.PORT) as peer, peer.makefile("rb") as reader:
                cuts, prefix = [], b""
                for piece in (HEAD.ljust(size - 1, b"x"), b"y", b"z" * extra):
                    peer.sendall(piece)
                    prefix += piece
                    cuts.append(observe.receive(proc, prefix))
                peer.sendall(b"\r\n\r\nxyz" + observe.GET)
                observe.response(reader, 200, b"xyz")
                observe.response(reader, 200, observe.HELLO)
                require(proc.poll() is None and observe.digest(binary) == build, "server changed")
                print(json.dumps(dict(arm=arm, binary=build, size=size, extra=extra,
                                      cuts=cuts, replies=2), separators=(",", ":")), flush=True)
    proc.stderr.close()


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--plain", action="store_true")
    mode.add_argument("--reverse", action="store_true")
    args = parser.parse_args()
    if not __debug__:
        parser.error("run with assertions enabled")
    root = args.root.resolve()
    if args.plain:
        binary = root / "plain/probe"
        print("probe", observe.digest(binary), flush=True)
        with observe.server([str(binary), str(observe.PORT)], observe.PORT):
            for case in (slow_heads.half, slow_heads.splits, slow_heads.trickle, slow_heads.deadline):
                print(case.__name__, case(observe.PORT), flush=True)
    else:
        for arm in ARMS[::-1] if args.reverse else ARMS:
            trace(root, arm, args.reverse)
