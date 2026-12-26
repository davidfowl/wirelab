"""Pair the two interpreter settings while retaining every incumbent outcome."""
import argparse
import json
import math
from pathlib import Path
import re
from statistics import median

from tests.server.admission.receipt_order import report as receipt
from tests.server.admission.resume_delay import report as wake
from .run import schedule

ARTIFACTS = {"Example.dll", "Http11.dll", "Meter.dll", "restore.so", "idle_slots.py"}


def load(path):
    return json.loads(path.read_text())


def metadata(info):
    if (any(type(info[k]) is not int or info[k] < 0 for k in ("client", "other", "original_us"))
            or info["client"] == info["other"] or info["original_us"] == 0
            or set(info["builds"]) != ARTIFACTS
            or any(not re.fullmatch("[a-f0-9]{64}", h) for h in info["builds"].values())):
        raise ValueError("wrong host configuration")


def extract(folder, info):
    for name, case, us in schedule():
        path = folder / name
        row = receipt.record(path, info, name, case)
        trace = load(path / "clients.json")
        wake.collect(trace, row, "restore")
        row.update(client_cpus=trace["client_cpus"], server_cpus=trace["server_cpus"], split=trace["split"])
        row["switch"] = load(path / "switch.json")
        yield row


def validate(info, rows):
    metadata(info)
    results = {}
    proofs, crossings = [], []
    end = 0
    for (name, case, us), row in zip(schedule(), rows, strict=True):
        if (row["client_cpus"] != [info["client"]] or row["server_cpus"] != [info["other"]]
                or row["split"] is not (case == "pipelined")):
            raise ValueError("unexpected placement or write pattern")
        obs = row["switch"]
        if (obs != dict(requested_us=us, before_us=us, after_us=us, restored_us=info["original_us"])
                or any(type(v) is not int for v in obs.values())):
            raise ValueError("switch interval not applied or restored")
        server = row["server"]
        for field in ("pause_ms", "reply_ms"):
            values = [row[field][q] for q in ("50", "99", "100")]
            if (any(type(v) not in (float, int) or not math.isfinite(v) or v < 0 for v in values)
                    or values != sorted(values)):
                raise ValueError("invalid percentiles")
        outer, start, finish, last = (server[k] for k in
                                      ("workers_start_ns", "start_ns", "end_ns", "workers_end_ns"))
        counters = (server["cpu_ns"], row["client_cpu_ns"], server["allocated_bytes"],
                    server["rss_bytes"], server["peak_rss_bytes"])
        if (any(type(v) is not int or v <= 0 for v in (outer, start, finish, last, *counters))
                or not end < outer <= start < finish <= last
                or max(server["cpu_ns"], row["client_cpu_ns"]) > last - outer
                or server["peak_rss_bytes"] < server["rss_bytes"]):
            raise ValueError("unexpected meter or overlapping launches")
        end = last
        proofs.extend(receipt.check(row, name))
        counts = wake.validate(row, "restore")
        for _, _, sample, _, _ in row["retained"]:
            if wake.classify(sample, "restore") == "during":
                crossings.append(sample)
        key = int(name.split("-")[0]), case, us
        if key in results:
            raise ValueError("duplicate launch")
        results[key] = row, counts
    return results, proofs, crossings


def summarize(results):
    for case in ("observed", "pipelined"):
        for us in (5000, 1000):
            launches = [results[b, case, us] for b in range(1, 5)]
            group = [r for r, _ in launches]
            totals = {k: sum(r[k] for r in group)
                      for k in ("replies", "failed", "unattempted", "included", "pauses_at_least_100ms")}
            totals["during"] = sum(c["during"] for _, c in launches)
            print(case, us, totals)
            print("median client CPU, server CPU, p99 pause, p99 reply, waiter in ms",
                  median(r["client_cpu_ns"] for r in group) / 1e6,
                  median(r["server"]["cpu_ns"] for r in group) / 1e6,
                  *(median(r[k]["99"] for r in group) for k in ("pause_ms", "reply_ms")),
                  median(r["waiter_ms"] for r in group))
            print("median server allocated B, peak RSS MiB, incumbent replies/s",
                  median(r["server"]["allocated_bytes"] for r in group),
                  round(median(r["server"]["peak_rss_bytes"] for r in group) / 2**20, 2),
                  round(median(r["replies"] * 1e9 / (r["server"]["end_ns"] - r["server"]["start_ns"])
                               for r in group)))
            overlap = dict(before=0, pressure=0, after=0, unknown=0)
            for row in group:
                if "inconclusive" in row:
                    print(row["name"], "inconclusive", row["inconclusive"])
                for miss in row["misses"]:
                    print(row["name"], "loss", miss["index"], miss["number"], miss["order"])
                for _, _, sample, _, _ in row["retained"]:
                    if wake.classify(sample, "restore") != "during":
                        continue
                    at = sample[0] + wake.LIMIT
                    pressure = row.get("pressure")
                    label = ("unknown" if not pressure else "before" if at < pressure["poll_ns"]
                             else "after" if at > pressure["accept_ns"] else "pressure")
                    overlap[label] += 1
            print("crossing vs poll to accept", overlap)
        for metric in ("pauses_at_least_100ms", "failed", "waiter_ms"):
            differences = [results[b, case, 1000][0][metric] - results[b, case, 5000][0][metric]
                           for b in range(1, 5)]
            print(metric, "1 minus 5 ms in block order", [round(d, 3) for d in differences])


def replay(path, export=None):
    if path.is_dir():
        info = load(path / "builds.json")
        rows = list(extract(path, info))
    else:
        info = load(path.with_suffix(".json"))
        rows = list(map(json.loads, path.read_text().splitlines()))
    results, proofs, crossings = validate(info, rows)
    receipt.prove(proofs)
    for i in range(0, len(crossings), 200):
        wake.prove_crossings(crossings[i:i + 200])
    summarize(results)
    if export:
        with export.with_suffix(".json").open("x") as f:
            print(json.dumps(info, indent=2), file=f)
        with export.with_suffix(".jsonl").open("x") as f:
            for row in rows:
                print(json.dumps(row), file=f)
    if any(r["failed"] or "inconclusive" in r for r in rows):
        raise SystemExit("Loss or incomplete pressure evidence retained")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("path", type=Path)
    cli.add_argument("--export", type=Path)
    args = cli.parse_args()
    replay(args.path, args.export)
