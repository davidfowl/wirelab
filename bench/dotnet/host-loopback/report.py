"""Replay the paired .NET loopback launches and apply the #149 slowdown rule."""
import argparse
from fractions import Fraction
import json
from pathlib import Path
import re
from statistics import median

TIERS = ("default", "disabled")
BUILDS = ("before", "after")
PAIRS = range(1, 9)
REQUESTS = 4096


def schedule():
    for tier in TIERS:
        for pair in PAIRS:
            for build in BUILDS if pair % 2 else reversed(BUILDS):
                yield tier, pair, build


def samples(rows, manifest=None):
    data = {}
    environment = set()
    libraries = {}
    for key, row in zip(schedule(), rows, strict=True):
        if not isinstance(row, dict) or tuple(row.get(k) for k in ("tier", "pair", "build")) != key:
            raise ValueError(f"expected launch {key}")
        if "error" in row:
            raise ValueError(f"failed launch {key} {row['error']}")
        for name in ("meter_sha", "store_sha", "request_sha", "library_sha"):
            if not isinstance(row.get(name), str) or not re.fullmatch("[0-9a-f]{64}", row[name]):
                raise ValueError(f"missing or malformed {name} in {key}")
        for field in ("pair", "server_cpu", "client_cpu", "requests", "warmup", "cpu_ns",
                      "wall_ns", "client_cpu_ns", "client_wait_ns", "allocated_bytes", "peak_rss_bytes",
                      "p50_ns", "p99_ns", "worker_wait_ns", "throttled_ns"):
            if field == "worker_wait_ns" and field in row and row[field] is None:
                continue
            if type(row.get(field)) is not int or row[field] < 0:
                raise ValueError(f"missing or invalid {field} in {key}")
        if (row["requests"], row["warmup"]) != (REQUESTS, 2048):
            raise ValueError(f"wrong workload in {key}")
        if min(row[k] for k in ("cpu_ns", "wall_ns", "client_cpu_ns", "peak_rss_bytes",
                                "p50_ns")) == 0 or row["p99_ns"] < row["p50_ns"]:
            raise ValueError(f"invalid timings or memory in {key}")
        if row["p99_ns"] > row["wall_ns"]:
            raise ValueError(f"response longer than the entire measurement in {key}")
        meter = row.get("meter")
        if not isinstance(meter, dict) or any(
            field not in meter or meter[field] != row[field]
            for field in ("worker_wait_ns", "allocated_bytes", "peak_rss_bytes")
        ):
            raise ValueError(f"inconsistent server counters in {key}")
        if (not all(type(meter.get(k)) is int for k in ("start_ns", "end_ns"))
                or meter["end_ns"] - meter["start_ns"] < row["wall_ns"]):
            raise ValueError(f"meter interval too short in {key}")
        if manifest is not None:
            hashes = manifest["sha256"][row["build"]]
            if (hashes["Http11.dll"] != row["library_sha"] or hashes["Store.dll"] != row["store_sha"]):
                raise ValueError(f"deployment differs from manifest in {key}")
        placement = row["server_cpu"], row["client_cpu"]
        if placement[0] == placement[1]:
            raise ValueError(f"shared CPU in {key}")
        environment.add((*placement, row["meter_sha"], row["store_sha"], row["request_sha"]))
        if len(environment) != 1:
            raise ValueError(f"placement, meter, store or request changed in {key}")
        build = row["build"]
        if libraries.setdefault(build, row["library_sha"]) != row["library_sha"]:
            raise ValueError(f"library changed for {build}")
        data[key] = row
    if libraries["before"] == libraries["after"]:
        raise ValueError("identical libraries")
    return data


def compare(data, tier):
    pairs = [(data[tier, pair, "before"], data[tier, pair, "after"]) for pair in PAIRS]
    losses = sum(a["cpu_ns"] < b["cpu_ns"] and a["wall_ns"] < b["wall_ns"] for a, b in pairs)

    def change(field):
        # Keep the strict 5% boundary exact even for the two middle ratios.
        return median(Fraction(100 * (b[field] - a[field]), a[field]) for a, b in pairs)

    cpu, wall = change("cpu_ns"), change("wall_ns")
    return cpu, wall, losses, losses >= 7 and min(cpu, wall) > 5


def summary(data, tier, build):
    rows = [data[tier, pair, build] for pair in PAIRS]

    def mid(field, unit=1):
        return median(r[field] / unit for r in rows)

    print(f"  {build}  server CPU {mid('cpu_ns', REQUESTS * 1000):.3f} us/req, "
          f"elapsed {mid('wall_ns', 1e6):.3f} ms, "
          f"{mid('allocated_bytes', REQUESTS):.2f} B/req, "
          f"peak RSS {mid('peak_rss_bytes', 2**20):.2f} MiB")
    print(f"    client CPU {mid('client_cpu_ns', 1e6):.3f} ms, "
          f"client wait {mid('client_wait_ns', 1e6):.3f} ms, "
          f"{median(REQUESTS * 1e9 / r['wall_ns'] for r in rows):.1f} req/s, "
          f"p50 {mid('p50_ns', 1000):.3f} us, p99 {mid('p99_ns', 1000):.3f} us")
    waits = [r["worker_wait_ns"] for r in rows if r["worker_wait_ns"] is not None]
    wait = f"{median(waits) / 1e6:.3f} ms" if waits else "unavailable"
    print(f"    worker wait {wait} ({len(waits)}/8 measured), "
          f"throttled {mid('throttled_ns', 1e6):.3f} ms ({sum(r['throttled_ns'] > 0 for r in rows)}/8 affected)")


def main(path, manifest=None):
    with path.open() as source:
        data = samples((json.loads(line) for line in source), manifest)
    flagged = []
    for tier in TIERS:
        print(f"{tier} tiering, medians of eight launches per build")
        for build in BUILDS:
            summary(data, tier, build)
        cpu, wall, losses, alert = compare(data, tier)
        print(f"  median paired change  CPU {float(cpu):+.3f}%, elapsed {float(wall):+.3f}%, "
              f"both slower in {losses}/8 pairs")
        tails = [100 * (data[tier, pair, "after"]["p99_ns"] / data[tier, pair, "before"]["p99_ns"] - 1)
                 for pair in PAIRS]
        print(f"  median paired p99 change {median(tails):+.1f}%, higher in {sum(t > 0 for t in tails)}/8 pairs")
        if alert:
            flagged.append(tier)
    if flagged:
        raise SystemExit("Investigate repeated slowdown with tiering " + ", ".join(flagged))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--manifest", type=Path)
    args = parser.parse_args()
    try:
        main(args.path, json.loads(args.manifest.read_text()) if args.manifest else None)
    except (ValueError, KeyError, TypeError, OSError) as error:
        parser.error(str(error))
