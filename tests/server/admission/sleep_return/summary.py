"""Replay the retained receive and sleep evidence and show paired costs."""
from collections import Counter
import json
from statistics import median

from .run import schedule
from .report import HERE, kind, metadata, prove, validate


def report(rows):
    samples = []
    for row, (name, _, _) in zip(rows, schedule(), strict=True):
        samples.extend(validate(row, name))
        # Only the published tables claim every loss was EOF. Raw replay
        # must still retain other failures from future launches.
        if any(m["error"] != "AssertionError(b'')" for m in row["misses"]):
            raise ValueError("retained loss does not match the reported EOF")
    prove(samples)
    print("waiters (ms)", min(r["waiter_ms"] for r in rows), max(r["waiter_ms"] for r in rows),
          "throttles", sum(r["throttles"] for r in rows))
    for case in ("ordinary", "active"):
        for arm in ("python", "native"):
            group = [r for r in rows if r["name"].endswith(f"{case}-{arm}")]
            print(case, arm, "replies/failures/unattempted/sleeps/long",
                  *(sum(r[key] for r in group) for key in ("replies", "failed", "unattempted", "sleeps", "long")))
            def mid(get):
                return round(median(get(r) for r in group), 3)
            print("median replies/s, p99 sleep and reply ms, client/server CPU ms, allocated/peak RSS MB",
                  mid(lambda r: r["replies"] * 1e9 / (r["server"]["end_ns"] - r["server"]["start_ns"])),
                  mid(lambda r: r["sleep_ms"]["99"]), mid(lambda r: r["reply_ms"]["99"]),
                  mid(lambda r: r["client_cpu_ns"] / 1e6), mid(lambda r: r["server"]["cpu_ns"] / 1e6),
                  mid(lambda r: r["server"]["allocated_bytes"] / 1e6),
                  mid(lambda r: r["server"]["peak_rss_bytes"] / 1e6))
            if arm == "native":
                print("crossings", sum((Counter(r["kinds"]) for r in group), Counter()))
                print("lost attempts", Counter(kind(m["native"]) if "native" in m else "unslept"
                                               for r in group for m in r["misses"]))
    print("launches with losses", [r["name"] for r in rows if r["failed"]])


if __name__ == "__main__":
    labels = ("first", "repeat")
    builds = [metadata(json.loads((HERE / (label + ".json")).read_text())) for label in labels]
    if builds[0] != builds[1]:
        raise ValueError("inconsistent application, library, helper or driver hashes")
    for label in labels:
        print(label)
        report([json.loads(line) for line in (HERE / (label + ".jsonl")).read_text().splitlines()])

    # Separate checkout and application build. Compare the driver and
    # native helper only, preserving the original pair's stricter check.
    integration = metadata(json.loads((HERE / "integration.json").read_text()))
    for key in ("idle_slots.py", "sleep_return.so"):
        if integration[key] != builds[0][key]:
            raise ValueError("integration driver or helper changed")
    print("integration")
    report([json.loads(line) for line in (HERE / "integration.jsonl").read_text().splitlines()])
