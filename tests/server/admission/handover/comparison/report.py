"""Require complete runs and reconcile attempts, completions and per-client progress."""
import argparse
from collections import Counter
import json
from math import isfinite
from pathlib import Path

from .run import CASES, SERVERS

OUTCOMES = ("announced", "reply", "empty", "partial", "pending")
PHASES = ("fresh", "reuse")


def check(row):
    n = row["clients"]
    c = Counter(row["counts"])
    keys = {f"{phase}_{outcome}" for phase in PHASES for outcome in OUTCOMES}
    if set(c) - keys - {"fresh", "reuse", "refused", "noticed"}:
        raise ValueError("unknown outcome")
    if not all(type(x) is int and x >= 0 for x in [*c.values(), *row["completed"]]):
        raise ValueError("invalid counter")
    for phase in PHASES:
        refused = c["refused"] if phase == "fresh" else 0
        if c[phase] != refused + sum(c[f"{phase}_{key}"] for key in OUTCOMES):
            raise ValueError("attempt without exactly one outcome")
    if c["fresh_pending"] + c["reuse_pending"] > n:
        raise ValueError("too many pending clients")
    if c["reuse"] + c["noticed"] > c["fresh_reply"] + c["reuse_reply"]:
        raise ValueError("reuse without a persistent reply")
    if len(row["completed"]) != n or len(row["first_ms"]) != n:
        raise ValueError("missing client")
    for done, first in zip(row["completed"], row["first_ms"]):
        if (done == 0) != (first is None) or (done and not 0 < first <= row["elapsed_ms"]):
            raise ValueError("inconsistent first reply")
    success = {p: c[f"{p}_reply"] + c[f"{p}_announced"] for p in PHASES}
    if sum(row["completed"]) != sum(success.values()):
        raise ValueError("completion counts disagree")
    if sum(x > 0 for x in row["completed"]) > success["fresh"]:
        raise ValueError("more successful clients than fresh replies")
    if min(row[k] for k in ("cpu_ns", "pss_kib", "rss_kib")) <= 0:
        raise ValueError("missing resource sample")
    samples = dict(**success, wire=sum(success.values()))
    for key in (*samples, "dispatch"):
        times = row["latency_ms"][key]
        if times == [None]*3:
            if samples.get(key, 0):
                raise ValueError("missing timing")
        elif (len(times) != 3 or not all(isfinite(t) and t >= 0 for t in times)
              or times != sorted(times) or samples.get(key) == 0):
            raise ValueError("invalid timing")


def read(lines, rounds=2, seconds=5):
    rows = {}
    for line in lines:
        row = json.loads(line)
        key = (row["limit"], row["clients"], row["server"], row["round"])
        if key in rows or row["seconds"] != seconds:
            raise ValueError("duplicate trial or wrong duration")
        check(row)
        rows[key] = row
    expected = {(limit, n, server, i) for limit, n in CASES
                for server in SERVERS for i in range(1, rounds + 1)}
    if set(rows) != expected or not rows:
        raise ValueError("incomplete comparison")
    return rows


def report(rows, rounds):
    print("limit clients server OK reused-empty/reused fresh-empty/fresh refused partial pending "
          "unserved first-max-ms CPU-us/OK mid-PSS-MiB dispatch-p99-ms")
    for limit, n in CASES:
        for server in SERVERS:
            runs = [rows[limit, n, server, i] for i in range(1, rounds+1)]
            c = sum((Counter(r["counts"]) for r in runs), Counter())
            replies = sum(sum(r["completed"]) for r in runs)
            first = [t for r in runs for t in r["first_ms"] if t is not None]
            cpu = sum(r["cpu_ns"] for r in runs)
            pss = sum(r["pss_kib"] for r in runs) / rounds / 1024
            print(limit or "default", n, server, replies, f"{c['reuse_empty']}/{c['reuse']}",
                  f"{c['fresh_empty']}/{c['fresh']}", c["refused"],
                  c["fresh_partial"] + c["reuse_partial"], c["fresh_pending"] + c["reuse_pending"],
                  n*rounds-len(first), max(first, default=None), round(cpu/replies/1000, 1) if replies else None,
                  round(pss, 2), max(r["latency_ms"]["dispatch"][1] or 0 for r in runs))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("results", type=Path)
    parser.add_argument("--rounds", type=int, default=2)
    parser.add_argument("--seconds", type=float, default=5)
    args = parser.parse_args()
    with args.results.open() as stream:
        report(read(stream, args.rounds, args.seconds), args.rounds)
