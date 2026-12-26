"""Audit the startup prefix without crediting any post-assertion attempts."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re
import subprocess

from .trace import ARMS, CASES, HERE, SEEDS

# Random(seed).Next(2, 6) in ListenerSchedules.Run on .NET 11.0.1.
SLOTS = (4, 2, 5, 3)


def require(condition, why):
    if not condition:
        raise ValueError(why)


def counts(row):
    arm, mode = row["arm"], row["mode"]
    n = row["slots"]
    require(n == SLOTS[row["seed"]] and mode in CASES[arm], "wrong setup")
    events = row["events"]
    tags = [event["kind"] for event in events]
    require(tags[:n+1] == ["register"] * n + ["aggregate"] and
            [e["slot"] for e in events[:n]] == list(range(n)), "setup order")
    require(tags.count("broadcast") == tags.count("drained") == 1 and
            set(tags[n+1:]) <= {"attempt", "broadcast", "drained"}, "publication markers")
    broadcast, drained = tags.index("broadcast"), tags.index("drained")
    attempts = []
    for i, event in enumerate(events):
        outside = i == broadcast and arm == "detached"
        require(event["local"] is (not outside and i != drained)
                and event["owner"] is (not outside), "context or thread")
        slot = event["slot"]
        if event["kind"] == "attempt":
            require(type(slot) is int and 0 <= slot < n and slot not in attempts, "invalid slot")
            if arm == "stored" or slot != 0:
                require(i > broadcast, "attempt before release")
            attempts.append(slot)
        elif i >= n:
            require(slot == -1, "unexpected slot marker")
    first = tags[:drained].count("attempt")
    final = len(attempts)
    require((row["first"], row["final"]) == (first, final), "wrong drain count")
    require(row["status"] == int(first != n), "changed first verdict")
    if mode == "held":
        require(drained < broadcast and first == 1, "escaped hold")
    if mode == "omit":
        require(attempts == [0] and first == 1 and broadcast < drained, "false followers ran")
    else:
        require(final == n, "incomplete diagnostic drain")
    if mode in ("stored", "captured"):
        require(first == n, "late local attempt")
    if mode in ("detached", "held"):
        require(any(e["kind"] == "attempt" and e["slot"] == 0 for e in events[:drained]),
                "missing first worker")
    return n, first, final


def audit(rows, reverse=False):
    arms = ARMS[::-1] if reverse else ARMS
    seeds = SEEDS[::-1] if reverse else SEEDS
    expected = [(arm, mode, seed) for arm in arms for mode in CASES[arm] for seed in seeds]
    pins, summary, args, results = {}, Counter(), [], []
    for row, case in zip(rows, expected, strict=True):
        require((row["arm"], row["mode"], row["seed"]) == case, "case order")
        digest = row["sha256"]
        require(re.fullmatch("[0-9a-f]{64}", digest) and pins.setdefault(case[0], digest) == digest,
                "binary changed")
        n, first, final = counts(row)
        args.append(f"{n},{first},{final}")
        results.append(f"{n} {final-first} {n-final}")
        summary[row["mode"], row["status"], final == n] += 1
    require(len(set(pins.values())) == len(ARMS), "same binary")
    actual = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", HERE / "Drain.lean",
                                      *args], text=True, timeout=60)
    require(actual.splitlines() == results, "wrong Lean counts")
    return summary


def records(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--reverse", action="store_true")
    options = parser.parse_args()
    summary = audit(records(options.path), options.reverse)
    print("mode exit all_after_diagnostic trials")
    for outcome, total in sorted(summary.items()):
        print(*outcome, total)
    raise SystemExit(int(any(status for _, status, _ in summary)))
