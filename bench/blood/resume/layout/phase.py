"""Time setup, fresh connection and verified replies in the unchanged half-head guard."""
from argparse import ArgumentParser
import json
from pathlib import Path
import time
from unittest.mock import patch

from bench.library import process_clock
from tests.library import slow_heads as guard
from ..packed.run import observe, require, timing
from .run import BASE, LAYOUTS

ORDER = LAYOUTS + LAYOUTS[::-1] + LAYOUTS


def trial(root, layout):
    binary = root / "plain" / layout
    build = timing.digest(binary)
    dials, replies, stamps, cpu = [], [], [], []
    connect, get = guard.connect, guard.get
    now = time.monotonic_ns

    def dial(port):
        start = now()
        peer = connect(port)
        dials.append([start, now()])
        return peer

    def reply(peer, wait):
        start = now()
        get(peer, wait)
        replies.append([start, now()])

    class Clock:
        sleep = staticmethod(time.sleep)

        @staticmethod
        def monotonic():
            cpu.append(cost())
            stamps.append(now())
            return stamps[-1] / 1e9

    with observe.server([str(binary), str(observe.PORT)], observe.PORT) as proc:
        cost = process_clock(proc.pid)
        with patch.object(guard, "connect", dial), patch.object(guard, "get", reply), \
                patch.object(guard, "time", Clock):
            result = guard.half(observe.PORT)
        require(proc.poll() is None, "early exit")
    require(build == timing.digest(binary), "build changed")
    row = dict(pin=BASE, layout=layout, binary=build, dials=dials, replies=replies,
               stamps=stamps, cpu=cpu, result=result)
    print(json.dumps(row, separators=(",", ":")), flush=True)


def check(rows, builds, reverse):
    order = ORDER[::-1] if reverse else ORDER
    require([r["layout"] for r in rows] == list(order), "half schedule")
    previous = 0
    for row in rows:
        require(row["pin"] == BASE and row["binary"] == builds[row["layout"]], "half build")
        calls, gets = row["dials"], row["replies"]
        require(len(calls) == 161 and len(gets) == 2, "half coverage")
        start, stop = row["stamps"]
        before, after = row["cpu"]
        require(type(before) is int and type(after) is int and 0 < before < after, "CPU")
        points = [previous, start, *(x for a, b in calls for x in (a, b)), *gets[0], stop, *gets[1]]
        require(all(type(x) is int for x in points) and len(points) == 329
                and all(a < b for a, b in zip(points, points[1:])), "clock order")
        require(gets[1][0] - stop >= guard.PARTED * 1e9, "early second GET")
        elapsed = (stop/1e9 - start/1e9) * 1000
        require(row["result"] == f"160 unfinished heads, a new client served {elapsed:.0f} ms after the first",
                "guard time")
        previous = gets[1][1]


def metrics(row):
    calls, gets = row["dials"], row["replies"]
    start, stop = row["stamps"]
    return dict(total=stop-start, setup=calls[-1][0]-start, longest=max(b-a for a, b in calls[:-1]),
                connect=calls[-1][1]-calls[-1][0], get=gets[0][1]-gets[0][0],
                later=gets[1][1]-gets[1][0], server=row["cpu"][1]-row["cpu"][0])


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--reverse", action="store_true")
    args = parser.parse_args()
    if not __debug__:
        parser.error("enable assertions")
    for arm in ORDER[::-1] if args.reverse else ORDER:
        trial(args.root.resolve(), arm)
