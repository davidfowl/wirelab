"""Separate the part of the inbound leg still inside ReadAsync after Go Write."""
from argparse import ArgumentParser
import gzip
import json
from pathlib import Path
from statistics import median

from .receive import MEASURE, WINDOWS, order, validate, windows

K = MEASURE // 100


def elapsed(row):
    return row[1] + row[2]


def compact(lines, output):
    for key, line in zip(order(), lines, strict=True):
        number, senders, peers = json.loads(line)
        if (number, senders) != key or type(number) is not int or type(senders) is not int:
            raise ValueError("unexpected launch")
        zero, tight, groups = windows(peers)
        # Keep the p99 boundary just outside the slowest 1%, plus the
        # two witnesses for the shared offset across all five phases.
        tails = [sorted(group, key=elapsed, reverse=True)[:K + 1] for group in groups]
        print(json.dumps([number, senders, zero, tight, tails], separators=(",", ":")), file=output)


def parts(row, offset):
    _, _, _, write, read, _, _, _, gap = row
    resume = gap + offset
    after = max(0, resume - write)
    return min(write, resume), after, min(read, after)


def summarize(rows, width):
    tail = rows[:K]
    total = sum(map(elapsed, tail))
    result = {"p99_us": elapsed(rows[K]) / 1000, "width_us": width / 1000}
    for label, offset in (("lo", 0), ("hi", width)):
        samples = [parts(row, offset) for row in tail]
        for name, values in zip(("during", "after", "receive"), zip(*samples), strict=True):
            result[name + "_" + label] = 100 * sum(values) / total
    result["arrival"] = 100 * sum(row[5] for row in tail) / total
    result["started"] = sum(row[4] > row[-1] + width for row in tail)
    result["early_lo"] = sum(row[-1] + width < row[3] for row in tail)
    result["early_hi"] = sum(row[-1] < row[3] for row in tail)
    # At body submission the offset is unchanged. Add only the three
    # consecutive server spans from resumption to submission.
    leads = [row[3] - (row[8] + row[5] + row[6] + row[7]) for row in tail]
    result["body_lo"] = sum(lead > width for lead in leads)
    result["body_hi"] = sum(lead > 0 for lead in leads)
    result["majority"] = sum(2 * parts(row, 0)[2] > elapsed(row) for row in tail)
    return result


def replay(lines):
    data = {}
    for key, line in zip(order(), lines, strict=True):
        number, senders, zero, tight, tails = json.loads(line)
        if (number, senders) != key or type(number) is not int or type(senders) is not int:
            raise ValueError("unexpected launch")
        width = validate(tight)
        if (validate(zero) < width or zero[-1] != 0 or max(zero[0], tight[0]) > WINDOWS + 1
                or len(tails) != WINDOWS):
            raise ValueError("wrong minimum or window count")
        for i, rows in enumerate(tails, 1):
            if len(rows) != K + 1 or any(validate(row) < width or row[0] != i for row in rows):
                raise ValueError("tail observations")
            if rows != sorted(rows, key=elapsed, reverse=True):
                raise ValueError("unordered tail")
            data[number, senders, i] = summarize(rows, width)
    return data


def report(data):
    print("Medians by launch. Shares in %, counts per 200 tail GETs.")
    print("senders window", *next(iter(data.values())))
    for senders in (1, 4):
        for i in range(1, WINDOWS + 1):
            rows = [d for (_, s, w), d in data.items() if (s, w) == (senders, i)]
            print(senders, i, *(f"{median(d[k] for d in rows):.2f}" for k in rows[0]))
        rows = [d for (_, s, _), d in data.items() if s == senders]
        for metric in ("during", "after", "receive"):
            lo = [d[metric + "_lo"] for d in rows]
            hi = [d[metric + "_hi"] for d in rows]
            print(senders, metric, "median share", round(median(lo), 2), "to", round(median(hi), 2),
                  "majority windows", sum(v > 50 for v in lo), "to", sum(v > 50 for v in hi), "of", len(rows))
        for k in ("started", "early_lo", "early_hi", "body_lo", "body_hi", "majority"):
            print(k, sum(d[k] for d in rows), "of", len(rows) * K)
    print("Maximum uncertainty µs", max(d["width_us"] for d in data.values()))


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("path", nargs="?", type=Path, default=Path(__file__).with_name("receive.jsonl.gz"))
    parser.add_argument("--from-full", type=Path)
    args = parser.parse_args()
    if args.from_full:
        with gzip.open(args.from_full, "rt") as lines, gzip.open(args.path, "xt") as output:
            compact(lines, output)
    with gzip.open(args.path, "rt") as lines:
        report(replay(lines))
