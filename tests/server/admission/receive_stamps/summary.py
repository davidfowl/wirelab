"""Check the saved result rows and replay the selected Linux observations."""
from collections import Counter
import json
from pathlib import Path
from statistics import median

from tests.library import busy_progress as progress
from .report import classify, prove
from .run import schedule
from .stamps import bounds, offsets

HERE = Path(__file__).resolve().parent


def in_range(n, low, high):
    return type(n) is int and low <= n <= high


def check_misses(row):
    start, end = row["server"]["start_ns"], row["server"]["end_ns"]
    last = start
    failed = {}
    for miss in row["misses"]:
        index, number = miss["index"], miss["number"]
        if (not in_range(index, 0, progress.SLOTS - 1) or index in failed or
                not in_range(number, 1, progress.ROUNDS)):
            raise ValueError("invalid failed request")
        failed[index] = number
        pause = miss["pause_ns"]
        progress.timeline.ordered(last, miss["failed"], end)
        progress.timeline.ordered(0, pause, miss["since_send_ns"], miss["failed"] - start)
        last = miss["failed"]
        if number > 1:
            before, after = miss["sleep"]
            progress.timeline.ordered(start, before, before + progress.PAUSE, after, last)
            if after - before > pause or round(pause / progress.MS, 3) > row["pause_ms"]["100"]:
                raise ValueError("inconsistent failed pause")
        elif "sleep" in miss:
            raise ValueError("unexpected first sleep")
    return failed


def check_sample(row, sample, width):
    start, verified, follow = sample["start"], sample["verified"], sample["next"]
    progress.timeline.ordered(row["before"][2], start, verified, follow, row["after"][0])
    pair = bounds(row["before"], row["after"], sample["packet"], start, verified)
    if pair != (sample["lo"], sample["hi"]) or classify(sample) != sample["kind"]:
        raise ValueError("incorrect receive interval")
    lo, hi = pair
    worst = row["worst"]
    if (hi - lo > width or verified - hi > worst["verified"] - worst["hi"] or
            round((lo - start) / progress.MS, 3) > row["to_packet_ms"]["100"] or
            round((verified - hi) / progress.MS, 3) > row["to_verified_ms"]["100"]):
        raise ValueError("selected interval exceeds reported maximum")
    # The initial request has no preceding suffix and no following sleep.
    if sample["number"] and (follow - verified < progress.PAUSE or
            round((follow - verified) / progress.MS, 3) > row["pause_ms"]["100"] or
            round((verified - start) / progress.MS, 3) > row["reply_ms"]["100"]):
        raise ValueError("inconsistent follow-up timing")


def validate(row, name):
    if row["name"] != name or row["waiter_error"] is not None or "inconclusive" in row:
        raise ValueError("unexpected launch or missing waiter")
    window = row["server"]["end_ns"] - row["server"]["start_ns"]
    if window <= 0 or not 0 <= row["waiter_ms"] <= round(window / progress.MS, 3):
        raise ValueError("waiter outside server measurement")
    if ("exception" in row) != bool(row["misses"]):
        raise ValueError("workload exception disagrees with losses")
    if (row["failed"] != len(row["misses"]) or
            row["replies"] + row["failed"] + row["unattempted"] != progress.SLOTS * (progress.ROUNDS + 1) or
            sum(progress.ROUNDS - m["number"] for m in row["misses"]) != row["unattempted"]):
        raise ValueError("wrong request counts")
    failed = check_misses(row)
    slept = row["replies"] + row["failed"] - 2 * progress.SLOTS
    pauses = row["pauses_at_least_100ms"]
    if not in_range(pauses, 0, slept):
        raise ValueError("invalid long pause count")
    if name.endswith("plain"):
        if (any(key in row for key in ("stamps", "worst", "gaps", "before", "after",
                                      "max_width_ns", "to_packet_ms", "to_verified_ms")) or
                any("previous" in m for m in row["misses"])):
            raise ValueError("plain run must have no stamps")
        return []
    if (set(row["gaps"]) != {"pause", "before_verification", "ambiguous", "short"} or
            any(type(n) is not int or n < 0 for n in row["gaps"].values())):
        raise ValueError("invalid interval counts")
    if row["stamps"] != row["replies"] or sum(row["gaps"].values()) != row["replies"] + row["failed"] - progress.SLOTS:
        raise ValueError("missing packet observations")
    # Only the initial follow-ups are excluded from the pause distribution.
    if not pauses <= row["gaps"]["pause"] <= pauses + progress.SLOTS:
        raise ValueError("inconsistent pause counts")
    low, high = offsets(row["before"], row["after"])
    progress.timeline.ordered(row["server"]["start_ns"], row["before"][0],
                              row["after"][2], row["server"]["end_ns"])
    width = row["max_width_ns"]
    if not in_range(width, 0, high - low):
        raise ValueError("width exceeds clock overlap")
    samples = [row["worst"]]
    for miss in row["misses"]:
        previous = miss["previous"]
        if (previous["index"] != miss["index"] or previous["number"] + 1 != miss["number"] or
                previous["next"] - previous["verified"] != miss["pause_ns"] or
                previous["next"] - previous["start"] != miss["since_send_ns"]):
            raise ValueError("wrong failed exchange")
        progress.timeline.ordered(previous["next"], miss["failed"], row["after"][0])
        if miss["number"] > 1:
            start, end = miss["sleep"]
            progress.timeline.ordered(previous["verified"], start, start + progress.PAUSE, end, previous["next"])
        samples.append(previous)
    seen, ports, peers = {}, {}, {}
    for sample in samples:
        index, number, port = sample["index"], sample["number"], sample["port"]
        if (not in_range(index, 0, progress.SLOTS - 1) or
                not in_range(number, 0, failed.get(index, progress.ROUNDS) - 1) or
                not in_range(port, 1, 65535) or ports.setdefault(index, port) != port or
                peers.setdefault(port, index) != index):
            raise ValueError("invalid verified request or peer")
        if seen.setdefault((index, number), sample) != sample:
            raise ValueError("conflicting records for one exchange")
        check_sample(row, sample, width)
    counts = Counter(s["kind"] for s in seen.values())
    if any(count > row["gaps"][kind] for kind, count in counts.items()):
        raise ValueError("missing selected intervals")
    return samples


def report(rows):
    examples = []
    for row, (name, _, _) in zip(rows, schedule(), strict=True):
        examples.extend(validate(row, name))
    prove(examples)
    print("waiter range (ms)", min(r["waiter_ms"] for r in rows), max(r["waiter_ms"] for r in rows),
          "max interval width (ns)", max(r.get("max_width_ns", 0) for r in rows))
    misses = [m for r in rows for m in r["misses"] if "previous" in m]
    if misses:
        sleeps = [(m["sleep"][1] - m["sleep"][0]) / 1e6 for m in misses if "sleep" in m]
        previous = [m["previous"] for m in misses]
        if sleeps:
            print("failed stamped sleeps (ms)", min(sleeps), max(sleeps))
        print("max upper bounds to packet, to verified (ms)",
              max(r["hi"] - r["start"] for r in previous) / 1e6,
              max(r["verified"] - r["lo"] for r in previous) / 1e6)
    for case in ("ordinary", "active"):
        for mode in ("plain", "stamp"):
            group = [r for r in rows if r["name"].endswith(f"{case}-{mode}")]
            print(case, mode, "verified, failed, unattempted",
                  *(sum(r[k] for r in group) for k in ("replies", "failed", "unattempted")),
                  "median incumbent replies per second",
                  round(median(r["replies"] * 1e9 / (r["server"]["end_ns"] - r["server"]["start_ns"])
                               for r in group)),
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
    for label in ("first", "repeat", "integration"):
        print(label)
        report([json.loads(line) for line in (HERE / (label + ".jsonl")).read_text().splitlines()])
