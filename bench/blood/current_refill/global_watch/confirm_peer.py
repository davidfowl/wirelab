"""Replay a forced estimator crossing while another connection needs the watch."""
from argparse import ArgumentParser
import json
import os
from time import monotonic_ns, sleep
from pathlib import Path
from unittest.mock import patch

from . import lone_peer
from ..gates import require

PINS = dict(normal="615f20d7d189040d9454b436586e9d8ee18d9ed3f45285170205ca6587157d53",
            late="f11251047667e38609722c6ecea518a031ab41bde0bc7bb8d43931e75861752a")


def separate(log, row):
    # Leave the verdict untouched. Wait only after both replies have
    # been read, before creating a third request on either connection.
    while True:
        lines = os.pread(log.fileno(), 65536, 0).splitlines()
        if sum(line.startswith(b"visit ") and line.split()[7:9] == [b"1", b"1"]
               for line in lines) == 2:
            row["separated"] = monotonic_ns()
            return
        require(monotonic_ns() - row["done"] < 1_000_000_000, "no separate visits")
        sleep(.001)


def check(row, mode):
    def held_visit(visits):
        held, = [int(m.split()[1]) for m in row["marks"] if m.startswith("hold ")]
        first, = [m for m in visits if m[6] == 1 and m[9] <= held]
        require(first[1] > 0 and first[2] == 50000 and first[3] == 0, "expected quick pop")
        return first

    result = lone_peer.progress(row, mode, PINS, held_visit, "confirmation")
    if "separated" in row:
        starts = [int(m.split()[10]) for m in row["marks"]
                  if m.startswith("visit ") and m.split()[7] == "2"]
        require(row["done"] <= row["separated"] <= min(starts), "reuse before separation")
    return result


def replay(path, trace=None):
    rows = map(json.loads, path.read_text().splitlines())
    results = [check(r, mode) for r, mode in zip(rows, PINS, strict=True)]
    if trace:
        with trace.open("x") as out:
            out.writelines(data for data, _ in results)
    return int([ok for _, ok in results] != [True, False])


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--capture", type=Path, nargs=2)
    parser.add_argument("--trace", type=Path)
    parser.add_argument("--separate", action="store_true")
    args = parser.parse_args()
    if args.capture:
        with patch.object(lone_peer, "PINS", PINS):
            lone_peer.capture(args.path, args.capture, before_reuse=separate if args.separate else None)
    raise SystemExit(replay(args.path, args.trace))
