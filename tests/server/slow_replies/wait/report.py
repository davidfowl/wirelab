"""Replay every launch, including comparison with both ordinary controls."""
import argparse
import math
from pathlib import Path
import re
from statistics import median

from ..dispatch.report import read, require, elapsed
from .run import ARMS, CASES, PIN, schedule

SLOW = ("paused", "immediate")
SERIES = (*SLOW, *CASES, "quiet")


def archive(case, directory=None):
    name = case.replace(" ", "") + ".jsonl"
    return read(directory / name if directory else Path(__file__).with_name(name + ".gz"))


def check(series):
    builds = {}
    expected = list(schedule(ARMS))
    for case in SERIES:
        rows = series[case]
        require([(r["round"], r["arm"]) for r in rows] == expected, "rotation")
        previous = 0
        for r in rows:
            require(r["pin"] == PIN and r["cpus"] == [0, 1], "environment")
            name = "ordinary" if r["arm"] == "repeat" else r["arm"]
            for key, field in [(name, "binary")] + ([] if case in SLOW else [("client", "load")]):
                value = r[field]
                require(re.fullmatch("[0-9a-f]{64}", value) and builds.setdefault(key, value) == value,
                        "binary identity")
            if case in SLOW:
                times = [r[k] for k in ("burst", "last", "awake", "start", "end", "finish")]
                require(r["drained"] is True and r["events"] == [] and "key" not in r, "plain drain")
                require(r.get("immediate", False) is (case == "immediate"), "probe timing")
                if case == "paused":
                    require(r["awake"] - r["last"] >= 300_000_000, "original pause")
                require(0 < elapsed(r) < 10**9, "one second")
                require(min(r[k] for k in ("hz", "ticks", "before_kib", "after_kib")) > 0, "resources")
            elif case == "quiet":
                times = [r["begin"]]
                require(r["idle_kib"] > 0, "initial memory")
                for key in ("wave1", "wave2"):
                    wave = r[key]
                    times.extend([wave["ended"], wave["sampled"]])
                    require(wave["requests"] == CASES["6 MiB"][-1], "large requests")
                    require(wave["sampled"] - wave["ended"] >= 10**9, "short quiet interval")
                    require(min(wave["closed_kib"], wave["quiet_kib"]) > 0, "quiet memory")
                times.append(r["finish"])
            else:
                times = [r["begin"], r["finish"]]
                size, _, _, requests = CASES[case]
                require(r["case"] == case and r["requests"] == requests, "prompt workload")
                require(0 <= r["new_connections"] <= requests, "redials")
                require(0 < float(r["p50_us"]) <= float(r["p99_us"]) < math.inf, "latency")
                require(0 < r["cpu_us_per_request"] < math.inf and min(r["idle_kib"], r["end_kib"]) > 0,
                        "resources")
                # rps and MiB/s round separately to whole and tenth units.
                require(r["rps"] > 0 and
                        abs(r["rps"] * size / 2**20 - r["mib_per_s"]) <= size / 2**21 + .050001,
                        "throughput")
            require(all(type(t) is int for t in times) and previous < times[0] < times[-1]
                    and times == sorted(times), "trial order")
            previous = times[-1]
    require(len(set(builds.values())) == 4, "distinct builds")


def metrics(case, row):
    if case in SLOW:
        return dict(probe_ms=elapsed(row)/1e6, cpu_ms=row["ticks"]*1000/row["hz"],
                    drain_ms=(row["finish"]-row["end"])/1e6, pss_kib=row["after_kib"])
    if case == "quiet":
        return dict(first_mib=row["wave1"]["quiet_kib"]/1024,
                    second_mib=row["wave2"]["quiet_kib"]/1024)
    return dict(cpu_us=row["cpu_us_per_request"], p99_us=float(row["p99_us"]),
                rps=row["rps"], pss_kib=row["end_kib"])


def outside(values, arm, field):
    below = above = 0
    for a, b, observed in zip(values["ordinary"], values["repeat"], values[arm], strict=True):
        below += observed[field] < min(a[field], b[field])
        above += observed[field] > max(a[field], b[field])
    return below, above


def report(series):
    check(series)
    for case in SERIES:
        values = {a: [metrics(case, r) for r in series[case] if r["arm"] == a] for a in ARMS}
        print(case)
        for arm in ("ordinary", "repeat", "glance", "park"):
            group = values[arm]
            print(arm, {k: round(median(r[k] for r in group), 3) for k in group[0]})
            if arm in ("glance", "park"):
                print("  lower/higher than both controls", {k: outside(values, arm, k) for k in group[0]})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, nargs="?", help="fresh uncompressed capture")
    args = parser.parse_args()
    report({case: archive(case, args.directory) for case in SERIES})
