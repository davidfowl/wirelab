"""Check the saved result rows and replay the selected Linux observations."""
import json
from pathlib import Path
from statistics import median

from tests.library import busy_progress as progress
from .report import classify, prove
from .run import schedule
from .stamps import bounds

HERE = Path(__file__).resolve().parent


def validate(row, name):
    if row["name"] != name or row["waiter_error"] is not None or "inconclusive" in row:
        raise ValueError("unexpected launch or missing waiter")
    if (row["failed"] != len(row["misses"]) or
            row["replies"] + row["failed"] + row["unattempted"] != progress.SLOTS * (progress.ROUNDS + 1) or
            sum(progress.ROUNDS - m["number"] for m in row["misses"]) != row["unattempted"]):
        raise ValueError("wrong request counts")
    if name.endswith("plain"):
        if any(key in row for key in ("stamps", "worst", "gaps", "before", "after")):
            raise ValueError("plain run must have no stamps")
        return []
    if row["stamps"] != row["replies"] or sum(row["gaps"].values()) != row["replies"] + row["failed"] - progress.SLOTS:
        raise ValueError("missing packet observations")
    samples = [row["worst"]]
    for miss in row["misses"]:
        previous = miss["previous"]
        if (previous["index"] != miss["index"] or previous["number"] + 1 != miss["number"] or
                previous["next"] - previous["verified"] != miss["pause_ns"] or
                previous["next"] - previous["start"] != miss["since_send_ns"]):
            raise ValueError("wrong failed exchange")
        if miss["number"] > 1:
            start, end = miss["sleep"]
            progress.timeline.ordered(previous["verified"], start, start + progress.PAUSE, end, previous["next"])
        samples.append(previous)
    for sample in samples:
        pair = bounds(row["before"], row["after"], sample["packet"], sample["start"], sample["verified"])
        if pair != (sample["lo"], sample["hi"]) or classify(sample) != sample["kind"]:
            raise ValueError("incorrect receive interval")
    return samples


def report(rows):
    examples = []
    for row, (name, _, _) in zip(rows, schedule(), strict=True):
        examples.extend(validate(row, name))
    prove(examples)
    for case in ("ordinary", "active"):
        for mode in ("plain", "stamp"):
            group = [r for r in rows if r["name"].endswith(f"{case}-{mode}")]
            print(case, mode, "verified, failed, unattempted",
                  *(sum(r[k] for r in group) for k in ("replies", "failed", "unattempted")),
                  "median run p99 pause, reply (ms)",
                  *(round(median(r[k]["99"] for r in group), 3) for k in ("pause_ms", "reply_ms")),
                  "median client, server CPU (ms)",
                  *(round(median(ns) / 1e6, 2) for ns in ([r["client_cpu_ns"] for r in group],
                                                        [r["server"]["cpu_ns"] for r in group])),
                  "median allocated bytes, peak RSS",
                  *(median(r["server"][k] for r in group) for k in ("allocated_bytes", "peak_rss_bytes")))
            if mode == "stamp":
                print("gaps", {k: sum(r["gaps"][k] for r in group) for k in group[0]["gaps"]})
    print("launches with losses", [r["name"] for r in rows if r["failed"]])


if __name__ == "__main__":
    for label in ("first", "repeat"):
        print(label)
        report([json.loads(line) for line in (HERE / (label + ".jsonl")).read_text().splitlines()])
