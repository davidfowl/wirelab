"""Validate the paired store trials and print a Markdown summary."""
import argparse
import csv
from pathlib import Path
from statistics import median

METRICS = ("trial held rate requests wall_ns cpu_ns queue_min idle_sockets held_sockets "
           "refill_sockets final_sockets rss_kib end_kib idle_ns refill_ns "
           "lag_64_ns service_64_ns due_64_ns lag_4_ns service_4_ns due_4_ns").split()


def validate(rows):
    groups = {}
    workloads = set()
    for row in rows:
        name = row["server"]
        r = {k: int(row[k]) for k in METRICS}
        if not name or any(n < 0 for n in r.values()):
            raise ValueError("missing server or negative observation")
        if not all(r[k] for k in ("requests", "rate", "wall_ns", "cpu_ns", "rss_kib", "end_kib")):
            raise ValueError("empty trial or missing resource measurement")
        if r["requests"] % 128:
            raise ValueError("partial connection in long lane")
        workloads.add((r["requests"], r["rate"]))
        group = groups.setdefault(name, [])
        trial = 1 + len(group)//2
        expected = (0, 6, 6, 0)[len(group) % 4]
        if (r["trial"], r["held"]) != (trial, expected):
            raise ValueError(f"{name} out of order at trial {trial}")
        if bool(r["queue_min"]) != bool(expected):
            raise ValueError("missing pressure evidence or unexpected queue")
        base = r["idle_sockets"]
        if (not base or (group and base != group[0]["idle_sockets"]) or
                r["held_sockets"] != base + expected or r["refill_sockets"] != base + 8 or
                r["final_sockets"] != base or r["refill_ns"] < r["idle_ns"]):
            raise ValueError("inconsistent socket recovery")
        for lifetime in (64, 4):
            due = r[f"due_{lifetime}_ns"]
            if due < max(r[f"lag_{lifetime}_ns"], r[f"service_{lifetime}_ns"]):
                raise ValueError("inconsistent latency percentiles")
        group.append(r)
    if len(workloads) != 1 or len({len(g) for g in groups.values()}) != 1:
        raise ValueError("missing or unmatched workloads")
    if any(len(group) % 4 for group in groups.values()):
        raise ValueError("incomplete trial rotation")
    return groups


def report(groups):
    print("| Server | Paused | CPU µs/GET | RSS MiB | Lag 64 | Due 64 | Lag 4 | Due 4 | Idle | Refill |")
    print("| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |")
    for name, rows in groups.items():
        for held in (0, 6):
            arm = [r for r in rows if r["held"] == held]
            cpu = median(r["cpu_ns"]/r["requests"]/1000 for r in arm)
            rss = median(r["rss_kib"]/1024 for r in arm)
            times = [median(r[k+"_ns"] for r in arm)/1e6 for k in
                     ("lag_64", "due_64", "lag_4", "due_4", "idle", "refill")]
            values = " | ".join(f"{n:.2f}" for n in times)
            print(f"| {name} | {held} | {cpu:.1f} | {rss:.1f} | {values} |")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path, default=Path(__file__).with_name("results.csv"), nargs="?")
    with parser.parse_args().file.open(newline="") as stream:
        report(validate(csv.DictReader(stream)))
