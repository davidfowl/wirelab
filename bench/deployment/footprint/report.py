"""Replay the paired footprint captures. Do not pool in the two incomplete runs."""
import json
from pathlib import Path
import re
import sys

from .run import check, schedule

HERE = Path(__file__).parent
CONTROL = "jit-held-probe"


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def validate(row):
    arm, count = row["arm"], row["peers"]
    for when in ("before", "after"):
        check(row[when], count)
    load = row["load"]
    if count:
        require(load["checked"] == 40_000 and load["warmup"] == 150_000 and
                min(load["wallNs"], load["cpuNs"]) > 0 and 0 <= load["p50us"] <= load["p99us"]
                and load["redials"] >= 0, "unverified load")
    else:
        require(load is None, "unexpected startup traffic")
    parts = row["parts"]
    require(min(row["rollup"], row["pss"], row["sum"]) > 0 and min(parts.values()) >= 0 and
            sum(parts.values()) == row["sum"], "PSS categories do not reconcile")
    if arm.endswith("-probe"):
        pre, post = row["natural"], row["collected"]
        for point in pre, post:
            g0, g1, g2 = point["collections"]
            require(g0 >= g1 >= g2 >= 0 and point["used"] > 0, "GC sample")
        require(post["collections"][2] >= pre["collections"][2] + 2 and
                post["allocated"] >= pre["allocated"] and post["lastCommitted"] > 0, "missing collection")
    else:
        require("collected" not in row and "natural" not in row, "instrumented stock")
    if arm.startswith("aot"):
        require("buffers" not in row and "stackMaps" not in parts and parts["image"] > 0, "AOT scope")
        return
    require(row["serverGC"] and row["heaps"] > 0 and 0 < row["matched"] <= row["threads"]
            and parts["stackMaps"] > 0, "runtime or stack coverage")
    require(0 < parts["gcLow"] <= parts["gcLow"] + row["gcUncertain"] <= row["sum"]
            and 0 <= row["codeLow"] <= row["codeHigh"] <= row["sum"], "range bounds")
    buffers = row["buffers"]
    groups = [buffers[k] for k in ("wire", "pool", "other")]
    require(buffers["wires"] >= count and buffers["sockets"] >= count + 1, "missing objects")
    require(sum(g["bytes"] for g in groups) <= buffers["managedBytes"] and
            all(0 <= g["count8192"] <= g["count"] and g["bytes"] >= g["count8192"] * 8216
                for g in groups), "byte array accounting")
    if arm.endswith("-probe"):
        require(buffers["wires"] == count, "unexpected Wire count after collection")
    if arm == CONTROL:
        require(buffers["wire"]["count8192"] == 2 * count, "undetected held leases")
    else:
        require(buffers["wire"]["count"] == 0, "nonempty Wire buffer")
        # A positive witness for the reader in ordinary captures. The held
        # control can keep both arrays on every Wire and leave the pool empty.
        require(buffers["pool"]["count8192"] > 0, "pool not recognized")


def replay(rows, failed=None):
    order = list(schedule(pilot=failed == "pilot"))
    if failed in ("pilot", "incomplete"):
        order = order[:19]
    require(len(rows) == len(order), "incomplete series")
    builds = {}
    for row, expected in zip(rows, order):
        require(tuple(row[k] for k in ("batch", "arm", "peers", "slots")) == expected, "launch order")
        digest = row["build"]
        require(re.fullmatch("[0-9a-f]{64}", digest) and builds.setdefault(row["arm"], digest) == digest,
                "changed build")
        validate(row)
    require(len(set(builds.values())) == len(builds), "duplicate builds")


def read(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


def report(rows):
    replay(rows)
    print("run arm peers slots natural_MiB sample_MiB GC_low_KiB stack_KiB wire_8192 pool_8192 heap_before_after_MiB")
    for r in rows:
        p, b = r["parts"], r.get("buffers")
        heap = " ".join(f"{r[k]['used']/2**20:.2f}" for k in ("natural", "collected") if k in r)
        print(r["batch"], r["arm"], r["peers"], r["slots"], f"{r['pss']/1024:.2f}", f"{r['rollup']/1024:.2f}",
              p.get("gcLow", "-"), p.get("stackMaps", "-"), b["wire"]["count8192"] if b else "-",
              b["pool"]["count8192"] if b else "-", heap)
    probes = {(r["batch"], r["peers"], r["slots"]): r["collected"]["used"]
              for r in rows if r["arm"] == "jit-probe"}
    for batch in (1, 2):
        four = probes[batch, 4, 1024]
        print("order", batch, "JIT collected MiB for 996 added slots then 996 added peers",
              f"{(four - probes[batch, 4, 28])/2**20:.2f}", f"{(probes[batch, 1000, 1024] - four)/2**20:.2f}")
    print("checked GETs including warmup and control", sum(
        r["load"]["checked"] + r["load"]["warmup"] for r in rows if r["load"]))


if __name__ == "__main__":
    for failed in ("pilot", "incomplete"):
        replay(read(HERE / f"{failed}.jsonl"), failed)
    report(read(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "trials.jsonl"))
