"""Check aggregate evidence without running either server."""
import json
import re
from pathlib import Path
from unittest.mock import patch

from ..full import replay as prior
from ..full.run import HEAD, SCHEDULE, require
from .run import ARMS, PINS, schedule, timing

HERE = Path(__file__).parent
TRACE = "4e1ac37f0acb9f3f97bcb72475c79b6816b18baff091010ffc1cb53b0b333634"
PLAIN = "6a3666a2a47fcd25eda0336562fbbd9b7652ea70042333bbc0fdc8a95e37afbb"


def read(name):
    return [json.loads(line) for line in (HERE / (name + ".jsonl")).read_text().splitlines()]


def check(rows, reverse=False):
    plan = [(arm, n, extra) for arm in ARMS for n, extra in SCHEDULE]
    if reverse:
        plan.reverse()
    require([(r["arm"], r["size"], r["extra"]) for r in rows] == plan, "schedule")
    # Require the original probe's exact results, using its own validator.
    with patch.object(prior, "ARMS", ("probe",)):
        prior.check([r for r in rows if r["arm"] == "probe"], reverse)
    line = HEAD.rindex(b"\n") + 1
    for row in rows:
        if row["arm"] != "window":
            continue
        require(row["binary"] == TRACE and row["replies"] == 2, "build or replies")
        n, extra = row["size"], row["extra"]
        active = int(n >= 4096)
        before, full, after = row["cuts"]
        for e, start, size, copies, room in (
            (before, 0, n-1, n-1 if n < 8192 else 0, n),
            (full, n-1, n, 0, n if active else 2*n),
            (after, n, n+extra, 0, 2*n),
        ):
            require(len(e) == 23 and all(type(v) is int and v >= 0 for v in e), "event")
            require(e[:5] == [start, line if start else 0, size, line, 0 if start else n-line],
                    "cursor or prefix")
            require(e[5] == 1 and e[12] == 2, "positive then empty receive")
            require(e[6:12] == [int(start != 0), 368, 376, copies, room, start], "handoff")
            # Visits can move between workers. Never require the previous
            # worker's capacity to carry over into this one.
            old, new, staged = e[20:]
            offered = active and start > 0
            require(old in (0, 4096, 8192) and new == max(old, n if offered else 0), "window size")
            require(staged == (extra if offered and start == n else 0), "staged bytes")
            grow = new + 8 if new > old else 0
            block = (2*n + 8)
            if start == 0:
                expected = [0, 0, 8192, 8200, 1, 0, 0]
            elif start < n:
                wait = grow if active else block
                expected = [active, 0, n, wait, int(wait > 0), wait, int(wait > 0)]
            else:
                expected = [active, active, 2*n, grow + active*block, int(grow > 0) + active, 0, 0]
            require(e[13:20] == expected, "allocation or append")


def check_times(data):
    with schedule():
        timing.check(data, PINS)
        for rows in data.values():
            for r in rows:
                want = PLAIN if timing.BUILD[r["arm"]] == "window" else prior.BUILDS["plain"]
                require(r["binary"] == want, "wrong uninstrumented binary")


def check_guards(lines):
    binary, half, splits, trickle, deadline = lines
    require(binary == "window " + PLAIN and splits == "splits 130 splits", "plain window")
    require(re.fullmatch(r"half 160 unfinished heads, a new client served [0-9]+ ms after the first", half),
            "half")
    prompt = re.fullmatch(r"trickle 32 clients, a prompt one waited at most ([0-9]+) ms", trickle)
    end = re.fullmatch(r"deadline ended within ([0-9]+[.][0-9]) s", deadline)
    require(prompt and int(prompt[1]) < 1000, "prompt")
    require(end and 9.8 < float(end[1]) < 11.6, "deadline")


if __name__ == "__main__":
    first = read("first")
    check(first)
    check(read("reverse"), True)
    prior.check_eof(read("eof"), first)
    check_guards((HERE / "guards.log").read_text().splitlines())
    data = timing.archive(HERE)
    check_times(data)
    with schedule():
        timing.report(data, PINS)
