"""Recount observed frames and arrays. A complete record can still fail the idle target."""
import argparse
import json
from pathlib import Path
import re

from bench.deployment.footprint.report import require
from .capture import N, SLOTS, run, schedule

HERE = Path(__file__).parent


def read(root=HERE):
    return [[json.loads(s) for s in (root / name).read_text().splitlines()]
            for name in ("frames.jsonl", "scratch.jsonl")]


def chain(arm, split):
    first = {"idle": ("FillCore", 112), "caller": ("TryFill", 104)}.get(arm, ("Fill", 104))
    calls = [first]
    if split:
        if arm == "caller":
            calls.append(("Fill", 64))
        calls.extend([("ReadMore", 96), ("RequestLine", 96)])
    calls.extend([("Session", 448), ("RunSessionAsync", 112), ("Serve", 160), ("ConnectionSlot", 128)])
    return sorted((name, size, nxt, SLOTS if name == "ConnectionSlot" else N)
                  for (name, size), (nxt, _) in zip(calls, calls[1:] + [("outside", 0)], strict=True))


def validate(row, case, builds):
    batch, arm, split, *width = case
    require((row["batch"], row["arm"]) == (batch, arm) and row["split"] is split and
            ([row["width"]] if "width" in row else []) == width, "schedule")
    require((row.get("pssKiB", 0) > 0) == bool(width), "process memory")
    pair = row["library"], row["host"]
    require(all(re.fullmatch("[0-9a-f]{64}", s) for s in pair) and
            builds.setdefault(arm, pair) == pair, "build changed")
    for key in ("before", "after"):
        run.check(row[key], N)
    require(row["checked"] == 2 * N and row["serverGC"] is True and 1 <= row["heaps"] <= 4,
            "response count or runtime")
    pre, post = row["prior"], row["collected"]
    for gc in (pre, post):
        gen0, gen1, gen2 = gc["collections"]
        require(gen0 >= gen1 >= gen2 >= 0 and gc["used"] > 0, "GC counters")
    require(post["collections"][2] >= pre["collections"][2] + 2 and
            post["allocated"] >= pre["allocated"] and post["lastCommitted"] > 0, "collection")
    observed = sorted((f["Name"], f["Size"], f["Next"], f["Count"]) for f in row["frames"])
    require(observed == chain(arm, split), "continuation chain")
    waits, buffers = row["waits"], row["buffers"]
    held = waits["positiveIdle"]
    require(type(held) is int and 0 <= held <= N and
            waits == (dict(empty=0, positiveIdle=0, partial=N) if split else
                      dict(empty=N - held, positiveIdle=held, partial=0)), "pending reads")
    small = N if arm == "scratch" and split and width[0] <= 256 else 0
    large = 2 * N - small if split else held
    require(buffers["wires"] == N and buffers["sockets"] > N and
            buffers["wire"] == dict(count=large + small, count8192=large,
                                    bytes=large * 8216 + small * 280), "direct arrays")
    groups = [buffers[k] for k in ("wire", "other", "pool")]
    require(all(0 <= a["count8192"] <= a["count"] and a["bytes"] >= a["count8192"] * 8216
                for a in groups) and sum(a["bytes"] for a in groups) <= buffers["managedBytes"],
            "heap totals")
    return held


def replay(frames, scratch):
    builds, misses = {}, []
    for rows, second in ((frames, False), (scratch, True)):
        for row, case in zip(rows, schedule(second), strict=True):
            held = validate(row, case, builds)
            if held:
                misses.append((row["arm"], row["batch"], held))
    require(len({dll for dll, _ in builds.values()}) == len(builds), "identical library")
    return misses


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, nargs="?", default=HERE)
    parser.add_argument("--describe", action="store_true")
    args = parser.parse_args()
    frames, scratch = read(args.root)
    misses = replay(frames, scratch)
    print(sum(r["checked"] for r in frames + scratch), "checked GETs")
    print("batch arm width direct_bytes pss_KiB heaps")
    for r in scratch:
        print(r["batch"], r["arm"], r["width"], r["buffers"]["wire"]["bytes"], r["pssKiB"], r["heaps"])
    print("Idle target", "FAIL" if misses else "PASS", "(arm, batch, pending nonempty reads)", misses)
    if misses and not args.describe:
        raise SystemExit(1)
