"""List the measured gaps and ties. Stop on any incomplete comparison."""
import argparse
import csv
import gzip
from pathlib import Path
from statistics import median
import sys

from bench.scale.active import report as active
from bench.scale.active.run import SIZES, WITH_HYPER
from bench.scale.idle import report as idle
from bench.scale.idle.run import RECOVERY, SIZES as IDLE_SIZES
from bench.scale.requests import report as requests
from bench.scale.requests.run import CASES

SERVERS = ("Blood", "Rattle", "C#")
ROUNDS = range(1, 6)


def issue(name, metric):
    # See #292, "Who fixes what?" Shared load and latency go to #9.
    if metric.endswith("MiB"):
        if name == "C#":
            return 296
        return 4
    if metric.startswith("cpu"):
        return 295 if name == "C#" else 297
    return 9


def measurements(row):
    if "case" in row:
        m = requests.metrics(row)
        return {"cpu-us": m["cpu_us"], "replies/s": m["rps"], "p50-us": m["p50"],
                "p99-us": m["p99"], "before-MiB": m["before"], "peak-MiB": m["peak"],
                "end-MiB": m["end"]}
    if "quiet" not in row:
        rate, cpu, p50, p99, _, _, _, before, peak, end = active.metrics(row)
        return {"cpu-us": cpu, "replies/s": rate, "p50-ms": p50, "p99-ms": p99,
                "before-MiB": before, "peak-MiB": peak, "end-MiB": end}
    cost, switches, p50, p99, _, _, rate, cpu, before, pause, peak, end = idle.metrics(row)
    values = {"cpu-quiet-ms/s": cost, "quiet-switches/s": switches,
              "first-p50-ms": p50, "first-p99-ms": p99, "replies/s": rate, "cpu-us": cpu,
              "before-MiB": before, "paused-MiB": pause, "peak-MiB": peak, "end-MiB": end}
    if "empty" in row:
        values["cpu-empty-ms/s"], values["empty-switches/s"] = idle.rates(row["empty"])
        for second, (_, kib) in zip(RECOVERY, row["after"], strict=True):
            values[f"after-{second}s-MiB"] = kib / 1024
    return values


def series(folder):
    with (folder / "active/trials.jsonl").open() as f:
        yield "active", SIZES, active.read(f, engines=WITH_HYPER)
    lines = (line for n in IDLE_SIZES for line in (folder / f"idle/quiet{n}.jsonl").read_text().splitlines())
    yield "idle", IDLE_SIZES, idle.read(lines, engines=WITH_HYPER)
    path = folder / "requests/trials.jsonl"
    with (path.open() if path.exists() else gzip.open(path.with_suffix(".jsonl.gz"), "rt")) as f:
        yield "request", CASES, requests.read(f, servers=WITH_HYPER)


def compare(metric, values):
    # Use the same peer in each round. The second nginx launch stays in
    # the table so the observer can see how much a repeat moves the result.
    higher = metric == "replies/s"
    medians = {name: median(samples) for name, samples in values.items()}
    best = (max if higher else min)(medians, key=medians.get)
    ref = medians[best]
    for name in SERVERS:
        value = medians[name]
        delta = ref - value if higher else value - ref
        gap = delta > 0 and 10 * delta >= ref
        worse = sum((x < y if higher else x > y)
                    for x, y in zip(values[name], values[best], strict=True))
        yield name, value, best, ref, worse, issue(name, metric) if gap else ""


def write(folder, stream):
    output = csv.writer(stream, lineterminator="\n")
    output.writerow(("suite", "case", "metric", "server", "median", "best median server",
                     "best median", "worse rounds", "issue"))
    for suite, cases, rows in series(folder):
        for case in cases:
            trials = {name: [rows[i, case, name] for i in ROUNDS] for name in WITH_HYPER}
            for name, group in trials.items():
                for row in group:
                    if row["status"] != "ok":
                        raise ValueError(f"{suite} {case} {name} round {row['round']}: {row['status']}")
            data = {name: list(map(measurements, group)) for name, group in trials.items()}
            for metric in data["Blood"][0]:
                values = {name: [m[metric] for m in group] for name, group in data.items()}
                for result in compare(metric, values):
                    output.writerow((suite, case, metric, *result))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", nargs="?", type=Path, default=Path(__file__).parent / "results")
    write(parser.parse_args().folder, sys.stdout)
