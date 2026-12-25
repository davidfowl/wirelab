"""Summarize the saved launches. Checking each request needs run --replay."""
import json
from pathlib import Path
from statistics import median

from tests.server.admission.drivers.run import progress, schedule

HERE = Path(__file__).parent / "results"


def read(path):
    groups = {}
    with path.open() as stream:
        for line, (name, case, driver) in zip(stream, schedule(), strict=True):
            row = json.loads(line)
            total = progress.SLOTS * (progress.ROUNDS + 1)
            if (row["name"] != name or row["failed"] != len(row["misses"]) or
                    row["replies"] + row["failed"] + row["unattempted"] != total):
                raise ValueError(f"unexpected workload or request count in {name}")
            if (row["waiter_error"] is not None or row["waiter_ms"] is None or
                    "inconclusive" in row or row["started_by_waiter"] != progress.SLOTS or
                    row["waiter_offset_ns"] < 200 * progress.MS or
                    row["attempts_by_waiter"] > total - progress.SLOTS - row["unattempted"]):
                raise ValueError(f"unmatched waiter in {name}")
            if sum(progress.ROUNDS - m["number"] for m in row["misses"]) != row["unattempted"]:
                raise ValueError(f"incorrect remaining requests in {name}")
            if sum(row["overlap"].values()) != row["pauses_at_least_100ms"]:
                raise ValueError(f"incorrect pause classification in {name}")
            groups.setdefault((case, driver), []).append(row)
    return groups


def report(path):
    groups = read(path)
    print(path.name, "verified, failed, unattempted, pauses >=100 ms, median pause p99 (ms),",
          "client CPU (ms), server CPU (ms), allocated (B), peak RSS (MiB), max callback delay (ms)")
    for key, rows in groups.items():
        meters = [r["server"] for r in rows]
        print(*key, *(sum(r[k] for r in rows) for k in
                      ("replies", "failed", "unattempted", "pauses_at_least_100ms")),
              round(median(r["pause_ms"]["99"] for r in rows), 2),
              round(median(r["client_cpu_ns"] for r in rows) / 1e6, 2),
              round(median(m["cpu_ns"] for m in meters) / 1e6, 2),
              median(m["allocated_bytes"] for m in meters),
              round(median(m["peak_rss_bytes"] for m in meters) / 2**20, 2),
              round(median(m["pool_max_ns"] for m in meters) / 1e6, 2))
    for case in ("ordinary", "active"):
        rows = groups[case, "threads"] + groups[case, "loop"]
        print(case, "overlap", {k: sum(r["overlap"][k] for r in rows) for k in rows[0]["overlap"]})


if __name__ == "__main__":
    for capture in ("paired", "repeat"):
        report(HERE / (capture + ".jsonl"))
