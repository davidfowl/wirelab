"""Bracket kernel receipt on just the queued GET, without moving its deadline."""
from argparse import ArgumentParser
from io import BufferedReader
from pathlib import Path
import subprocess
from threading import local
from time import monotonic_ns
from unittest.mock import patch

from tests.library import idle_slots
from tests.server.admission.receive_stamps import stamps
from . import armed_tail as tail
from .. import dispatch
from ..gates import require


class Reader(stamps.StampedReader):
    def __init__(self, peer, sample):
        super().__init__(peer)
        self.sample = sample
        sample.update(port=peer.getsockname()[1], reads=[])

    def readinto(self, buffer):
        begin = monotonic_ns()
        size = super().readinto(buffer)
        end = monotonic_ns()
        if size:
            self.sample["reads"].append((begin, end, size, self.last))
        return size


def capture(path, plain, marked, reverse):
    role = local()
    original = idle_slots.admitted
    connect = idle_slots.Client.__init__

    def opened(self, port):
        connect(self, port)
        sample = getattr(role, "sample", None)
        if sample is not None:
            self.reader.close()
            self.reader = BufferedReader(Reader(self.peer, sample))

    def timed(port, trace=None, before_reply=None):
        # Other threads may reconnect while admitted() runs.
        role.sample = trace["receipt"] = dict(before=stamps.clock())
        try:
            return original(port, trace, before_reply)
        finally:
            role.sample["after"] = stamps.clock()
            del role.sample

    with patch.object(idle_slots, "admitted", timed), patch.object(idle_slots.Client, "__init__", opened):
        tail.capture.capture(path, plain, marked, reverse)


def interval(waiter, write):
    sample = waiter["receipt"]
    before, after = sample["before"], sample["after"]
    require(sample["port"] == waiter["port"] and before[2] <= waiter["start"] <= waiter["connected"]
            <= write <= waiter["received"] <= after[0], "waiter identity or bracket")
    # Only one outstanding GET. Refuse to assign one stamp to a sequence of reads.
    require(len(sample["reads"]) == 1, "single data read")
    begin, end, size, packet = sample["reads"][0]
    require(size > 0 and waiter["sent"] <= begin <= end <= waiter["received"], "read clocks")
    return stamps.bounds(before, after, packet, write, end)


def grade(values):
    start, first, write, lo, hi, verified = values
    require(0 <= start <= first <= write <= lo <= hi <= verified, "interval order")
    deadline = start + dispatch.LIMIT
    if verified < deadline:
        return "timely"
    if first >= deadline:
        return "lateSuffix"
    if lo >= deadline:
        return "lateReceipt"
    return "lateCheck" if hi < deadline else "uncertain"


def vector(row, parts, view):
    waiter = row["trace"]["waiter"]
    first = waiter["received"] - parts["tail"]
    write = first
    if view:
        marks = [line.split(" ", 2) for line in row["marks"]]
        visit, = [tail.seat.turnover.Visit(*map(int, fields.split()))
                  for port, _, fields in marks if int(port) == waiter["port"]]
        write = visit.write
        require(first == view.first and view.accepted <= write, "waiter visit")
    lo, hi = interval(waiter, write)
    return waiter["start"], first, write, lo, hi, waiter["received"]


def cross_check(vectors):
    rows = [",".join(map(str, v)) for v in vectors]
    result = subprocess.check_output(["lean", "-DwarningAsError=true", "--run",
                                      Path(__file__).with_name("WaiterReceipt.lean"), *rows],
                                     text=True, timeout=30)
    require(result.splitlines() == list(map(grade, vectors)), "Lean classification")


def replay(path, reverse, trace=None):
    status = tail.replay(path, reverse, trace)
    vectors = []
    for row, parts, view in tail.seat.records(path, reverse, tail.capture.PINS):
        values = vector(row, parts, view)
        vectors.append(values)
        start, first, write, lo, hi, verified = values
        require((grade(values) == "timely") == row["passed"], "changed grade")
        print(row["name"], row["arm"], grade(values), "attempt, earliest, latest, verified ns",
              first-start, lo-start, hi-start, verified-start)
    cross_check(vectors)
    return status


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--reverse", action="store_true")
    parser.add_argument("--capture", type=Path, nargs=2, metavar=("PLAIN", "MARKED"))
    parser.add_argument("--trace", type=Path)
    args = parser.parse_args()
    if args.capture:
        capture(args.path, *args.capture, args.reverse)
    raise SystemExit(replay(args.path, args.reverse, args.trace))
