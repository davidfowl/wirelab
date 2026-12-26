"""Replay timings, repeated process windows and independent strace summaries."""
import argparse
import json
from math import isfinite
from pathlib import Path
import re
from statistics import median

from .run import CONNECTIONS, COUNT, MATCHED, SERVERS, TRACE_COUNT, plan
from .threads import GROUPS

COMMON = set("round server checked redials".split())
TIMING = set("wall_ns cpu_ns p50_us p99_us groups_ns residual_ns matched renamed lost added".split())


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def integer(value, floor=0):
    return type(value) is int and value >= floor


def check(row, series):
    trace = series == "trace"
    fields = COMMON | ({"calls"} if trace else TIMING)
    if series in ("age", "matched"):
        fields.add("window")
    require(row.keys() == fields, "wrong measurement fields")
    require(integer(row["round"], 1) and integer(row.get("window", 1), 1), "bad trial id")
    count = TRACE_COUNT if trace else COUNT
    require(integer(row["checked"]) and row["checked"] == count and integer(row["redials"])
            and row["redials"] <= count, "wrong GET or reconnect count")
    if series == "matched":
        # See Lifetime.lean. A trial starts with four partly used sockets.
        require(COUNT == 40000 and CONNECTIONS == 4 and 397 <= row["redials"] <= 403,
                "impossible number of replacements")
    if trace:
        require(isinstance(row["calls"], dict) and row["calls"], "missing trace")
        for name, (calls, errors) in row["calls"].items():
            require(re.fullmatch(r"[a-zA-Z0-9_]+", name) and name != "total"
                    and integer(calls, 1) and integer(errors) and errors <= calls, "wrong syscall counts")
        return

    for key in ("cpu_ns", "wall_ns", "matched", "renamed", "lost", "added"):
        require(integer(row[key], int(key in ("cpu_ns", "wall_ns", "matched"))), "invalid " + key)
    require(all(type(row[k]) in (float, int) and isfinite(row[k]) for k in ("p50_us", "p99_us"))
            and 0 < row["p50_us"] <= row["p99_us"], "invalid latency")
    groups = row["groups_ns"]
    require(isinstance(groups, dict) and groups and groups.keys() <= set(GROUPS.values()) | {"other"}
            and all(integer(v) for v in groups.values()), "invalid groups")
    require(type(row["residual_ns"]) is int and sum(groups.values()) + row["residual_ns"] == row["cpu_ns"],
            "thread CPU and residual do not reconcile")


def read(lines, series, rounds=5):
    servers = ("C#",) if series == "age" else MATCHED if series == "matched" else SERVERS
    windows = range(1, 4 if series in ("age", "matched") else 2)
    expected = ((n, server, w) for n, _, server in plan(rounds, servers, [CONNECTIONS]) for w in windows)
    rows = {}
    for key, line in zip(expected, lines, strict=True):
        row = json.loads(line)
        check(row, series)
        require(key == (row["round"], row["server"], row.get("window", 1)), "unexpected trial order")
        rows[key] = row
    require(rows, "empty series")
    return rows


def cost(row, group):
    value = row[group] if group in ("cpu_ns", "residual_ns") else row["groups_ns"].get(group, 0)
    return value / row["checked"] / 1000


def report(folder, rounds):
    for series in ("time", "age", "trace", "matched"):
        with (folder / (series + ".jsonl")).open() as stream:
            data = read(stream, series, rounds)
        print(series, sum(r["checked"] for r in data.values()), "replies")
        if series == "trace":
            print("server calls/GET futex/GET epoll waits/GET redials")
        else:
            print("server window CPU-us/GET pool sockets jit gc other residual req/s p50-us p99-us redials")
        for server, window in dict.fromkeys((s, w) for n, s, w in data):
            rows = [data[n, server, window] for n in range(1, rounds+1)]
            redials = [r["redials"] for r in rows]
            if series == "trace":
                for_names = (None, ("futex", "futex_waitv"), ("epoll_wait", "epoll_pwait", "epoll_pwait2"))
                values = [median(sum(c for k, (c, _) in r["calls"].items() if not names or k in names)
                                 / r["checked"] for r in rows) for names in for_names]
                print(server, *[round(x, 3) for x in values], redials)
                continue
            values = [median(cost(r, key) for r in rows)
                      for key in ("cpu_ns", "pool", "sockets", "jit", "gc", "other", "residual_ns")]
            print(server, window, *[round(x, 3) for x in values],
                  round(median(r["checked"] * 1e9 / r["wall_ns"] for r in rows)),
                  median(r["p50_us"] for r in rows), median(r["p99_us"] for r in rows), redials)
        if series in ("age", "matched"):
            for key in ("cpu_ns", "jit", "pool", "sockets"):
                print(key, "third minus first us/GET", [round(cost(data[n, "C#", 3], key) -
                      cost(data[n, "C#", 1], key), 3) for n in range(1, rounds+1)])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, nargs="?", default=Path(__file__).parent)
    parser.add_argument("--rounds", type=int, default=5)
    args = parser.parse_args()
    report(args.folder, args.rounds)
