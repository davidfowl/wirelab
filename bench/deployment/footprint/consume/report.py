"""Compare process costs by batch and replay recorded admissions."""
import argparse
import json
from pathlib import Path
from statistics import median

from ..credit import report as credit
from ..credit.capture import MIB, PEERS, builds, require
from . import orders
from .capture import BIN, HERE, MODES, schedule

ARCHIVE = {
    "Credit.dll": "101a7b64791261c684f4affdcebf2bb1fe10c7b1045e860f91d7952b7b7e9f85",
    "Http11.dll": "637e22ce75a820ff5c9bc058ecc0bb60eb7605b7c9824987d5dfa63a817b77f2",
    "Credit.runtimeconfig.json": "61967546b0e36f19315f729893499d38533ccbdacf275af75252ba63c8a7d4e9",
}


def read(path=None):
    with (path or HERE / "trials.jsonl").open() as data:
        require(json.loads(next(data)) == (builds(BIN) if path else ARCHIVE), "builds")
        return list(map(json.loads, data))


def check(rows):
    for row, plan in zip(rows, schedule(), strict=True):
        label = plan[-1]
        require((row["label"], row["mode"]) == (label, MODES[label]), "endpoint order")
        for wave in row["waves"]:
            current = wave["peak_rss_kib"]
            require(type(current) is int and current > 0, "peak RSS")

    def plans():
        for batch, size, encoding, _ in schedule():
            yield batch, size, encoding

    return credit.check(rows, plan_for=plans, is_streaming=lambda row: row["mode"] == "streaming")


def costs(wave):
    start, end = wave["initial"], wave["returned"]
    elapsed = (end["wall_ns"] - start["wall_ns"]) / 1e9
    return {
        "cpu_ms/op": (end["cpu_ns"] - start["cpu_ns"]) / 1e6 / PEERS,
        "alloc_KiB/op": (end["allocated"] - start["allocated"]) / 1024 / PEERS,
        "MiB/s": PEERS * wave["size"] / MIB / elapsed,
        "wave_ms": elapsed * 1000,
        "held_PSS": wave["held"]["pss"]["Pss"] / 1024,
        "quiet_PSS": wave["quiet"]["pss"]["Pss"] / 1024,
        "503_ms": wave["refusal_ns"] / 1e6,
    }


def summarize(rows):
    # Give every process one vote even when reporting repeated waves.
    results = {}
    for row in rows:
        key = (row["size"] // MIB, row["encoding"], row["label"])
        waves = row["waves"]
        first, *rest = map(costs, waves)
        repeated = {metric: median(w[metric] for w in rest) for metric in first}
        # VmHWM readings can recede. Keep those observations visible.
        peak = max(w["peak_rss_kib"] for w in waves)
        results.setdefault(key, []).append((first, repeated, peak / 1024))
    for phase, title in enumerate(("first", "repeated")):
        print(title, "size_MiB framing label", *first, "process_peak_RSS")
        for key, group in sorted(results.items()):
            numbers = [median(run[phase][metric] for run in group) for metric in first]
            print(*key, *(f"{x:.3f}" for x in [*numbers, median(run[2] for run in group)]))
    print("paired repeats, streaming lower CPU / higher throughput than both controls")
    for size, encoding in sorted({key[:2] for key in results}):
        triples = list(zip(*(results[size, encoding, label] for label in "ABS"), strict=True))
        cpu = sum(s[1]["cpu_ms/op"] < min(a[1]["cpu_ms/op"], b[1]["cpu_ms/op"]) for a, b, s in triples)
        rate = sum(s[1]["MiB/s"] > max(a[1]["MiB/s"], b[1]["MiB/s"]) for a, b, s in triples)
        print(size, encoding, cpu, rate, "of", len(triples))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path, nargs="?", help="new recording checked against the local build")
    rows = read(parser.parse_args().path)
    waves = check(rows)
    orders.verify(rows)
    print(len(waves), "waves,", sum(w["cgroup"]["nr_throttled"] for w in waves), "quota throttles")
    drops = [a["peak_rss_kib"] - b["peak_rss_kib"] for row in rows
             for a, b in zip(row["waves"], row["waves"][1:]) if a["peak_rss_kib"] > b["peak_rss_kib"]]
    print(len(drops), "VmHWM decreases, largest", max(drops, default=0), "KiB")
    summarize(rows)
