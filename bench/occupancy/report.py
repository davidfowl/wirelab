"""Validate the paired store trials and print a Markdown summary."""
import argparse
import csv
from pathlib import Path
from statistics import median

MIN_QUIET_NS = 500_000_000

METRICS = ("trial held rate requests wall_ns cpu_ns queue_min idle_sockets held_sockets "
           "refill_sockets final_sockets rss_kib end_kib idle_ns refill_ns "
           "lag_64_ns service_64_ns due_64_ns lag_4_ns service_4_ns due_4_ns").split()


def validate_retention(row, r):
    held = r["held"]
    events = ["before(0)", f"held({held},{held})", "release",
              *(f"first({i})" for i in range(1, 9)), "full(8)",
              *(f"second({i})" for i in range(1, 9)), "recovered(0,0)"]
    if row["events"].split() != events:
        raise ValueError("incomplete recovery trace")
    for phase in ("before", "blocked", "refilled", "quiet"):
        for unit in ("pss_kib", "anon_kib", "ns"):
            key = f"{phase}_{unit}"
            r[key] = int(row[key])
        if not 0 < r[f"{phase}_anon_kib"] <= r[f"{phase}_pss_kib"]:
            raise ValueError("inconsistent proportional memory")
    if (r["before_ns"] < 0 or r["blocked_ns"] - r["before_ns"] < r["wall_ns"]
            or r["refilled_ns"] - r["blocked_ns"] < r["refill_ns"]
            or r["quiet_ns"] - r["refilled_ns"] < MIN_QUIET_NS):
        raise ValueError("inconsistent sampling times")
    for key in ("open_tx_bytes", "blocked_tx_bytes"):
        r[key] = int(row[key])
        if r[key] < held or (held == 0 and r[key] != 0):
            raise ValueError("inconsistent send queues")


def validate(rows, *, retention=False):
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
        if retention:
            validate_retention(row, r)
        group.append(r)
    if len(workloads) != 1 or len({len(g) for g in groups.values()}) != 1:
        raise ValueError("missing or unmatched workloads")
    if any(len(group) % 4 for group in groups.values()):
        raise ValueError("incomplete trial rotation")
    if retention and not {"C#", "Blood", "Rattle"} <= groups.keys():
        raise ValueError("missing native server")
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


def trace(rows, path):
    # Emit observations in recorder order. One ordinal tick per event.
    with path.open("x") as output:
        for row in rows:
            name = f"{row['server']} trial {row['trial']} paused {row['held']}"
            scenario = 1 if int(row["held"]) else 2
            print(f'trace "{name}"', file=output)
            print(f"  from scenario {scenario} seed 0", file=output)
            print("  expect holds", file=output)
            for tick, event in enumerate(row["events"].split()):
                print(f"  {event} {tick}", file=output)


def paired(groups):
    print("| Server | Queued MiB | Blocked KiB | Refilled KiB | Quiet KiB | Quiet anonymous KiB |")
    print("| --- | ---: | ---: | ---: | ---: | ---: |")
    for name, rows in groups.items():
        control = [row for row in rows if row["held"] == 0]
        pressure = [row for row in rows if row["held"] == 6]

        def difference(phase, field="pss"):
            def delta(row):
                return row[f"{phase}_{field}_kib"] - row[f"before_{field}_kib"]
            return median(delta(p) - delta(c) for p, c in zip(pressure, control, strict=True))

        queued = median(r["blocked_tx_bytes"] for r in pressure) / 2**20
        values = [difference(phase) for phase in ("blocked", "refilled", "quiet")]
        values.append(difference("quiet", "anon"))
        print(f"| {name} | {queued:.2f} | " + " | ".join(f"{v:+g}" for v in values) + " |")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path, default=Path(__file__).with_name("results.csv"), nargs="?")
    parser.add_argument("--retention", action="store_true")
    parser.add_argument("--trace", type=Path, help="write ordinal Vigil observations from retention data")
    args = parser.parse_args()
    with args.file.open(newline="") as stream:
        rows = list(csv.DictReader(stream))
    groups = validate(rows, retention=args.retention or args.trace is not None)
    report(groups)
    if args.retention or args.trace:
        paired(groups)
    if args.trace:
        trace(rows, args.trace)
