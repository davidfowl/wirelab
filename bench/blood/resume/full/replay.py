"""Check the two recorded orders at the exact capacities and on resumed input."""
import json
from pathlib import Path
import re

from .run import ARMS, HEAD, SCHEDULE, require

HERE = Path(__file__).parent
BUILDS = {
    "prior": "0e954781f7b717c3c6546e9edc8ded9bc77811c542d7828d2f5c9f0960f38922",
    "probe": "f84f7d36b9de4c15b3c4b1c0d14f4f42dd99b3ae556d879b262bc09651f01f75",
    "plain": "ce93113db454dccd8070234e8a36ca7ae2847547fe62d13cb49ac8568d03b6da",
}


def check(rows, reverse=False):
    plan = [(arm, n, extra) for arm in ARMS for n, extra in SCHEDULE]
    if reverse:
        plan.reverse()
    require([(r["arm"], r["size"], r["extra"]) for r in rows] == plan, "schedule")
    line = HEAD.rindex(b"\n") + 1
    for row, (arm, n, extra) in zip(rows, plan):
        require(row["binary"] == BUILDS[arm] and row["replies"] == 2, "listener or replies")
        before, full, after = row["cuts"]
        probe = int(arm == "probe" and n >= 4096)
        split = int(probe and extra > 1)
        for e, start, old, size, copies, room in (
            (before, 0, 0, n-1, n-1 if n < 8192 else 0, n),
            (full, n-1, n-1, n, 0, n if probe else 2*n),
            (after, n, n+split, n+extra, 0, 2*n),
        ):
            require(len(e) == 20 and all(type(v) is int and v >= 0 for v in e), "event")
            require(e[:5] == [old, line if start else 0, size, line, 0 if start else n-line],
                    "scan or cursor")
            require(e[6:12] == [int(start != 0), 368, 376, copies, room, start], "handoff")
            require(e[5] == 1 + int(start == n)*split and e[12] == e[5]+1, "receives")
        # Reads, scratch offers and transfers, room before the last attempt,
        # total heap charge and count, then the last attempt's charge and count.
        require(before[13:] == [0, 0, 8192, 8200, 1, 0, 0], "initial allocation")
        wait = 72 if probe else 2*n+8
        require(full[13:] == [probe, 0, n, wait, 1, wait, 1], "waiting allocation")
        require(after[13:] == [probe, probe, 2*n, probe*(72+2*n+8), 2*probe, 0, 0],
                "resumed allocation")


def check_eof(rows, first):
    waiting = [r for r in first if r["size"] >= 4096 and r["extra"] == 1]
    require(len(rows) == len(waiting) == 4, "EOF schedule")
    for row, ref in zip(rows, waiting):
        require((row["arm"], row["size"], row["binary"], row["extra"], row["cuts"]) ==
                (ref["arm"], ref["size"], ref["binary"], 0, ref["cuts"][:2]), "EOF boundary")
        require(re.fullmatch(r"HTTP/1\.1 400 \r\nDate: [^\r\n]+\r\nConnection: close\r\n"
                             r"Content-Length: 0\r\n\r\n", row["reply"]), "EOF response")


def guards(lines):
    build, half, splits, trickle, deadline = lines
    require(build == "probe " + BUILDS["plain"] and splits == "splits 130 splits", "plain build")
    require(re.fullmatch(r"half 160 unfinished heads, a new client served \d+ ms after the first", half),
            "half")
    prompt = re.fullmatch(r"trickle 32 clients, a prompt one waited at most (\d+) ms", trickle)
    end = re.fullmatch(r"deadline ended within (\d+\.\d) s", deadline)
    require(prompt and int(prompt[1]) < 1000, "prompt")
    require(end and 9.8 < float(end[1]) < 11.6, "deadline")


if __name__ == "__main__":
    for name in ("first", "reverse"):
        rows = [json.loads(s) for s in (HERE/f"{name}.jsonl").read_text().splitlines()]
        check(rows, name == "reverse")
        if name == "first":
            check_eof([json.loads(s) for s in (HERE/"eof.jsonl").read_text().splitlines()], rows)
            print("4 truncated heads, each 400 and close")
        print(name, "parked bytes at exact capacity, bytes charged on last receive, positive reads on +17")
        for r in rows:
            if r["extra"] == 17:
                _, full, after = r["cuts"]
                print(r["arm"], r["size"], full[10], full[18], after[5])
    guards((HERE/"guards.log").read_text().splitlines())
    print("plain half, splits, trickle and deadline passed")
