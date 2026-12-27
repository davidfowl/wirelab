"""Verify the original controls and tie the shipping JIT to the reader experiments."""
import argparse
import json
from pathlib import Path
from statistics import median

from bench.deployment import report as deployments
from bench.deployment.heap.compare import KINDS
from bench.deployment.heap.report import group, validate_watch
from bench.scale.active.report import metrics
from bench.scale.idle.report import require

HERE = Path(__file__).parent
ORIGINAL = deployments.HERE / "trials.jsonl"


def matrix(path):
    with path.open() as stream:
        builds, rows = deployments.read(stream)
    require(all(r["status"] == "ok" for samples in rows.values() for r in samples),
            "incomplete deployment run")
    return builds, rows


def compare(before, after):
    for key in ("active", "nginx", "rattle", "blood"):
        require(before[key] == after[key], f"changed control: {key}")
    for key in ("jit/Http11.dll", "self/Http11.dll", "trim/Http11.dll", "native/Store"):
        require(before[key] != after[key], f"old C# build: {key}")


def reconcile(builds, active, wake, profiles):
    require(set(profiles) == set(KINDS) - {"repeat"}, "unexpected GC sample set")
    for name, record in profiles.items():
        require(all(record.get(k) == active[name][0][k] for k in ("app", "library", "client")),
                "different GC sample build")
    validate_watch({k: v["sample"] for k, v in profiles.items()})
    for name in KINDS:
        for a, b in zip(active[name], wake[name], strict=True):
            require(all(a[key] == b[key] for key in ("app", "library", "client")),
                    "reader changed between schedules")
            require(a["client"] == builds["active"], "different driver")
            if name == "both":
                require(a["library"] == builds["jit/Http11.dll"] and
                        a["app"] == builds["jit/Store.dll"], "different shipping reader")


def summarize(root):
    old, baseline = matrix(ORIGINAL)
    new, trials = matrix(root / "trials.jsonl")
    compare(old, new)
    active = group(root / "active.jsonl", KINDS, active=True)
    wake = group(root / "wake.jsonl", KINDS)
    profiles = json.loads((root / "profiles.json").read_text())
    reconcile(new, active, wake, profiles)

    deployments.report(trials)
    print("PSS MiB: warm minus PUT (old, new), last reply (old, new), change")
    for name, samples in trials.items():
        pairs = baseline[name], samples
        warm = [median(t["warm_kib"] - t["idle_kib"] for t in rows) / 1024 for rows in pairs]
        end = [median(t["end_kib"] for t in rows) / 1024 for rows in pairs]
        print(name, *(f"{x:.2f}" for x in warm + end), f"{end[1]/end[0]-1:+.1%}")

    print("Live MiB, grouped array row (see live.report for exact sizes), paused MiB, wake p99 ms, GET/s, CPU us, p99 ms, end MiB")
    for name, samples in active.items():
        heap = profiles[name]["sample"] if name in profiles else None
        live = (f"{heap['live']/2**20:.2f}", heap["arrays"]) if heap else ("-", "-")
        paused = median(r["paused_kib"] for r in wake[name]) / 1024
        latency = median(r["burst"]["release_us"][1] for r in wake[name]) / 1000
        columns = list(zip(*(metrics(t) for t in samples)))
        print(name, *live, f"{paused:.2f}", f"{latency:.2f}",
              *(f"{median(columns[i]):.2f}" for i in (0, 1, 3, 9)))
    cost = {n: sum(t["cpu_ns"] for t in rows) / sum(t["checked"] for t in rows) / 1000
            for n, rows in active.items()}
    mean = (cost["stock"] + cost["repeat"]) / 2
    print("Total CPU us/GET", {n: round(v, 2) for n, v in cost.items()})
    print("Shipping vs stock mean", f"{cost['both']/mean-1:+.1%}",
          "vs wait", f"{cost['both']/cost['wait']-1:+.1%}")
    for key in ("paused_kib", "end_kib", "cpu_ns"):
        rows = wake if key == "paused_kib" else active
        for control in ("wait", "stock", "repeat"):
            ratios = [a[key] / b[key] for a, b in zip(rows["both"], rows[control], strict=True)]
            print(key, "shipping /", control, *(f"{x:.3f}" for x in ratios))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, nargs="?", default=HERE)
    summarize(parser.parse_args().root)
