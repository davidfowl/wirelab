"""Validate native evidence before comparing a startup setting with separate builds."""
import argparse
from collections import Counter
import gzip
import json
from pathlib import Path
from statistics import median

from ...clock.replay import read, require
from ..cost import cpu
from ..replay import audit
from . import trace
from .run import ARMS, schedule

HERE = Path(__file__).parent


def records(group, directory=HERE):
    if group == "trace":
        with gzip.open(directory / "trace.jsonl.gz", "rt") as stream:
            return list(map(json.loads, stream))
    return read(directory / (group + ".jsonl"))


def verify(group, data):
    info, *rows = data
    earlier = read(HERE.parent / "fixed.jsonl")[0]
    require(info["cpus"] == [0, 1] and info["group"] == group, "different placement or group")
    hashes = info["hashes"]
    require(len(hashes) == len(set(hashes.values())) == 3 and len(hashes["runtime"]) == 64
            and all(hashes[p + "/plain"] == digest for p, digest in earlier.items()), "build mismatch")
    for r, (block, case, load, arm) in zip(rows, schedule(group), strict=True):
        require((r["block"], r["case"], r["load"], r["arm"]) == (block, case, load, arm), "trial order")
        require(r["policy"] == ARMS[arm][1] and r["kind"] == "plain", "wrong policy")
        require(("events" in r) == (group == "trace"), "wrong logging mode")
        if case in ("fixed", "spare"):
            n = 16 if case == "fixed" else 6
            require(all(type(r[k]) is int and r[k] >= 0 for k in
                        ("lost", "lost_new", "noticed", "announced", "last_announced", "reconnects")),
                    "invalid connection counts")
            require(r["least"] == 40 and r["batches"] == 40 * n
                    and r["elapsed_ns"] < 10_000_000_000, "unequal work")
            require(0 <= r["last_announced"] <= n and r["reconnects"] == r["announced"]
                    - r["last_announced"] + r["noticed"] + r["lost"] + r["lost_new"], "wrong reconnects")
            if case == "fixed":
                audit(dict(r, case="crowded"))
                if group == "trace":
                    require(r["events"], "missing crowded observations")
                    require(r["passed"], "unexpected crowded trace failure")
            else:
                require(r["passed"] and not r["events"] and not any(r[k] for k in
                        ("announced", "noticed", "lost", "lost_new", "reconnects")), "spare control failed")
        else:
            audit(r)
    return rows


def replay(directory=HERE):
    logged, timed, reverse = (records(g, directory) for g in ("trace", "timed", "reverse"))
    require(logged[0]["hashes"] == timed[0]["hashes"] == reverse[0]["hashes"], "different binaries")
    observed = verify("trace", logged)
    runs = [verify("timed", timed), verify("reverse", reverse)]
    totals = {}
    for r, counts in zip(observed, trace.check(observed), strict=True):
        key = r["case"], r["policy"]
        totals.setdefault(key, Counter()).update(counts)
        if r["case"] == "waiter":
            require(counts["retired"] == 1 and r["passed"], "missing waiter retirement")
        if r["case"] == "reuse":
            current = r["policy"] == "current"
            require(r["passed"] != current and counts["retired"] == int(current), "reuse control failed")
            if current:
                # This trace carries slot numbers, not remote addresses. It
                # cannot identify which connection ultimately used the slot.
                [retired] = [e for e in r["events"] if e[-1] == 3]
                require(retired[2] < r["reuse_send_ns"], "selection after attempted reuse")
    return totals, runs


def costs(runs, load):
    subset = [r for r in runs if r["load"] == load]
    for arm in ARMS:
        sample = [r for r in subset if r["arm"] == arm]
        print(load, arm, "server us", round(median(map(cpu, sample)), 1),
              "client us", round(median(r["client_ns"]/640_000 for r in sample), 1),
              "elapsed ms", round(median(r["elapsed_ns"]/1e6 for r in sample)),
              "reconnects", median(r["reconnects"] for r in sample),
              "admission p99 ms", median(r["admission_p99_ms"] for r in sample),
              "peak KiB", max(r["peak_kib"] for r in sample))
    gap, same, separate = [], [], []
    for block in sorted({r["block"] for r in subset}):
        c = {r["arm"]: cpu(r) for r in subset if r["block"] == block}
        base = (c["A"] + c["B"]) / 2
        gap.append(abs(c["A"] - c["B"]) / base)
        same.append(c["W"] / base - 1)
        separate.append(c["T"] / c["S"] - 1)
        print(block, *(round(c[k], 1) for k in ARMS))
    print(f"median gap {median(gap):.1%}, same {median(same):+.1%}, separate {median(separate):+.1%}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", nargs="?", type=Path, default=HERE)
    totals, series = replay(parser.parse_args().directory)
    for key, counts in totals.items():
        print(*key, dict(counts))
    for group, runs in zip(("timed", "reverse"), series, strict=True):
        print(group)
        for load in ("shared", "competing"):
            costs(runs, load)
    failures = [r for runs in series for r in runs if not r["passed"]]
    print("timed misses", len(failures), "of", sum(map(len, series)))
    raise SystemExit(int(bool(failures)))
