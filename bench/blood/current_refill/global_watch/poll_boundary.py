"""Did a split GET wait for Blood to return from poll, or for an earlier ready event?"""
from argparse import ArgumentParser
from collections import Counter
import gzip
import json
import subprocess
from pathlib import Path
from unittest.mock import patch

from . import kernel_round as kernel, receipt_budget
from ..gates import require

PIN = "4d7d4353b9e1f1166d32d5e22f005d9a6669542aa6817f870cb60c1a6319f879"


def capture(path, binary, reverse):
    with patch.object(receipt_budget.wake_budget, "MARKED", PIN), \
            patch.object(receipt_budget, "stamped", kernel.observed):
        receipt_budget.capture(path, binary, reverse)


def partition(row):
    """Correlate by dispatch and output times, rejecting ambiguous or stale marks."""
    calls, original = {}, []
    for line in row["marks"]:
        parts = list(map(int, line.split()))
        require(len(parts) == 13, "poll record")
        original.append(" ".join(map(str, parts[:9])))
        if not parts[2]:
            continue  # initial or waiter, may have no dispatch mark
        key = parts[4], parts[7]
        begin, end, position, size = parts[9:]
        require(key not in calls and 0 < begin <= end <= key[0] and 0 <= position < size,
                "unmatched poll or position")
        calls[key] = parts[9:]
    base = dict(row, arm="marked", marks=original)
    records, (low, high), _, visits = kernel.clocks(base)
    vectors, schedule, counts = [], [], Counter()
    for i, (attempt, spans) in enumerate(visits):
        to_end = after_end = before_start = 0
        for j, span in enumerate(spans, 1):
            a, stamp, _, v = records[i * 41 + j]
            lo, hi = stamp - high, stamp - low
            called = a + span[0]
            key = called, v - span[4]
            require(key in calls, "missing dispatch")
            begin, end, position, size = calls.pop(key)
            require(hi <= end, "TX may follow poll")
            if j == 40:
                continue
            vectors.append((lo, hi, begin, end, called))
            counts["before" if hi < begin else "during" if begin <= lo else "uncertain"] += 1
            counts["solo"] += size == 1
            counts["later"] += position > 0
            counts["longer"] += end - hi > called - end
            to_end += end - hi
            after_end += called - end
            before_start += max(0, begin - hi)
        schedule.append((attempt, to_end, after_end, before_start))
    require(not calls and len(vectors) == 312, "unused dispatch")
    return base, vectors, schedule, counts


def analyze(row):
    base, vectors, schedule, counts = partition(row)
    result = kernel.analyze(base)
    data = "".join(" ".join(map(str, v)) + "\n" for v in vectors)
    out = subprocess.check_output(["lean", "-DwarningAsError=true", "--run",
                                   Path(__file__).with_name("PollBoundary.lean")],
                                  text=True, input=data, timeout=45)
    require([tuple(map(int, line.split())) for line in out.splitlines()] ==
            [(e - h, e - l, c - e) for l, h, _, e, c in vectors], "poll partition")
    first = min(schedule, key=lambda path: path[0])
    require(first[0] == result["first"] and first[1] + first[2] == result["to_call_low"], "first sender")
    # Only charge [max(TX, entry), return] to the wait bracket. A
    # transmission before entry can spend a long time in other work.
    earliest = min(t - sum(end - max(begin, lo) for lo, _, begin, end, _ in vectors[i*39:(i+1)*39])
                   for i, (t, _, _, _) in enumerate(schedule))
    latest = min(t - w + pre for t, w, _, pre in schedule)
    require(earliest <= latest, "inverted savings")
    counts.update(first=result["first"], waiter=result["waiter"], to_end=first[1], after_end=first[2],
                  before_start=first[3], uncertainty=result["uncertainty"],
                  without_to_end=min(t - w for t, w, _, _ in schedule),
                  without_overlap_low=earliest, without_overlap_high=latest,
                  without_scan=min(t - s for t, _, s, _ in schedule))
    return counts


def replay(path, reverse):
    missed = False
    with gzip.open(path) as stream:
        for row, n in zip(map(json.loads, stream), receipt_budget.order(reverse), strict=True):
            require("failure" not in row and (row["name"], row["arm"], row["sha256"], row["probe"]) ==
                    (n, "server", PIN, None), "order or build")
            print(json.dumps(dict(name=n, server_cpu_ms=row["server_cpu_ms"], client_cpu_ms=row["client_cpu_ms"],
                                  peak_kib=row["peak_kib"], **analyze(row))))
            missed |= not row["passed"]
    return int(missed)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--capture", type=Path)
    parser.add_argument("--reverse", action="store_true")
    args = parser.parse_args()
    if args.capture:
        capture(args.path, args.capture, args.reverse)
    raise SystemExit(replay(args.path, args.reverse))
