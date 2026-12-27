"""Compare within a round. Changing the store also changes the handler contract."""
import json
from pathlib import Path
import re
from statistics import median
import sys

from ..check import require, validate_batch, validate_timing
from .run import CASES_TO_RUN, MODES, SENDERS, plan

HERE = Path(__file__).parent


def read(path):
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    require(rows and rows[0].keys() == {"load", "reply", "store"}
            and all(re.fullmatch("[0-9a-f]{64}", v) for v in rows[0].values()), "manifest")
    return rows[0], rows[1:]


def validate(rows, reverse):
    for r, key in zip(rows, plan(reverse), strict=True):
        require((r["trial"], r["case"], r["senders"], r["mode"]) == key
                and type(r["senders"]) is int, key)
        validate_batch(r, key, r["case"])
        validate_timing(r, key, {"trial", "case", "senders", "mode", "requests", "dials"}, 1)


def report(rows):
    cases = [(case, SENDERS) for case in CASES_TO_RUN] + [("64 KiB", 1)]
    for size, senders in cases:
        print(size, "senders", senders, "| CPU, user, system, runnable wait (us/GET) | GET/s | p50, p99 us | end KiB | dials")
        groups = {}
        modes = MODES if senders == SENDERS else MODES[:2]
        for mode in modes:
            group = [r for r in rows if (r["case"], r["senders"], r["mode"]) == (size, senders, mode)]
            groups[mode] = group
            cpu = median(r["cpu_ns"] / 1000 / r["requests"] for r in group)
            split = [median(r[k] * 1e6 / r["hz"] / r["requests"] for r in group)
                     for k in ("user_ticks", "system_ticks")]
            wait = median(r["wait_ns"] / 1000 / r["requests"] for r in group)
            rate = median(r["requests"] * 1e9 / r["wall_ns"] for r in group)
            print(mode, *(round(v, 2) for v in (cpu, *split, wait)), round(rate),
                  *(median(r[k] for r in group) for k in ("p50_us", "p99_us", "end_kib", "dials")))
        pairs = modes[:4]  # The mutable store is a separate control.
        for base, variant in zip(pairs, pairs[1:]):
            delta = [b["end_kib"] - a["end_kib"] for a, b in zip(groups[base], groups[variant], strict=True)]
            print(variant, "-", base, "end PSS KiB", *delta)
            for metric in ("cpu_ns", "p99_us"):
                ratios = [b[metric] / a[metric] for a, b in zip(groups[base], groups[variant], strict=True)]
                print(variant, "/", base, metric, *(round(x, 3) for x in ratios),
                      "median", round(median(ratios), 3), "lower", sum(x < 1 for x in ratios))


def check(folder):
    artifacts, first = read(folder / "results.jsonl")
    repeat_artifacts, repeat = read(folder / "reverse.jsonl")
    require(artifacts == repeat_artifacts, "binaries differ")
    validate(first, False)
    validate(repeat, True)
    return first, repeat


if __name__ == "__main__":
    initial, reverse = check(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE)
    print("Initial")
    report(initial)
    print("Reversed")
    report(reverse)
