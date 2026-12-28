"""Account for each slow-path Look, including those with no completed request."""
from argparse import ArgumentParser
from collections import Counter
import gzip
import json
from pathlib import Path
import subprocess

from . import look_capture, service
from .. import dispatch, split
from ..gates import require

HERE = Path(__file__).resolve().parent
QUICK = 50_000


def outcome(kind, tag, seen):
    require(0 < tag < 2**64 and 0 <= seen < 2**64, "turn range")
    if kind == "drain":
        require(seen in (0, 1), "drain")
        return "ending" if seen else "drained"
    require(kind == "take" and (not seen or seen >= tag), "older or unknown take")
    return "none" if not seen else "same" if seen == tag else "newer"


def analyze(row, pending=False):
    # Log lines can arrive out of order, even the consumer before the sender.
    recipients, sent, projection, identities = {}, {}, [], {}
    turns, acquired = set(), set()
    counts, overall = Counter(), Counter()
    observed = []
    rooms = int(row["name"])
    for line in row["marks"]:
        kind, *fields = line.split()
        part, turn, *values = map(int, fields)
        key = part, turn
        require(0 <= part < rooms and 0 <= turn < 2**64, "room or turn")
        if kind != "visit":
            seen, = values
            require(key not in recipients, "duplicate consumption")
            recipients[key] = outcome(kind, turn, seen)
            if kind == "take":
                observed.append((turn, seen, recipients[key]))
                if seen:
                    require((part, seen) not in acquired, "watch taken twice")
                    acquired.add((part, seen))
            continue

        cost, status, *clocks = values
        accepted, slot, number, count, called, began, head, write, done = clocks
        require(0 <= slot < 8 // rooms and identities.setdefault(accepted, (part, slot)) == (part, slot),
                "moved seat")
        require(0 <= cost <= 400_000 and 0 <= status <= (4 if pending else 3), "hint")
        require(turn or (not cost and not status), "not popped")
        if turn:
            require(key not in turns, "duplicate publication")
            turns.add(key)
        require(not status or cost > QUICK, "quick offer")
        if count:
            projection.append(" ".join(map(str, clocks)))
        else:
            require(status and not any((number, head, write, done)), "empty visit")
        earlier = count == 1 and 1 <= number <= 39
        if status == 1:
            sent[key] = earlier
        else:
            label = ("channel" if not turn else "quick" if cost <= QUICK else "busy",
                     "sent", "full", "closed", "suppressed")[status]
            overall[label] += 1
            if earlier:
                counts[label] += 1

    require(recipients.keys() == sent.keys(), "unmatched notification")
    for key, earlier in sent.items():
        overall[recipients[key]] += 1
        if earlier:
            counts[recipients[key]] += 1
    result = service.correlate(dict(row, marks=projection))
    require(len(projection) == 329 and counts.total() == 312, "request coverage")
    return counts, overall, observed, result


def records(file, reverse, pending=False):
    pins = look_capture.PENDING if pending else look_capture.PINS
    require(split.idle_slots.LIMIT * 10**9 == dispatch.LIMIT == 10**9, "deadline changed")
    with gzip.open(file, "rt") as stream:
        for line, (n, arm) in zip(stream, service.order(reverse), strict=True):
            row = json.loads(line)
            require("failure" not in row and (row["name"], row["arm"], row["sha256"]) ==
                    (n, arm, pins[arm]), "case or binary")
            require(min(row[k] for k in ("server_cpu_ms", "client_cpu_ms", "peak_kib")) > 0, "cost")
            p = dispatch.path(row["trace"])
            require(p["elapsed"] == round(row["waiter_ms"] * split.MS)
                    and row["passed"] is (p["elapsed"] < dispatch.LIMIT), "deadline")
            require(arm == "marked" or not row["marks"], "plain marks")
            yield row, p, analyze(row, pending) if arm == "marked" else None


def replay(file, reverse, pending=False):
    observations = []
    failed = False
    for row, p, detail in records(file, reverse, pending):
        failed |= not row["passed"]
        print(row["name"], row["arm"], *(round(row[k], 3) for k in
              ("waiter_ms", "server_cpu_ms", "client_cpu_ms", "peak_kib")),
              "first, excess sleep, reply, tail ms", *(round(x / split.MS, 3) for x in
              (p["elapsed"] - p["tail"], p["excess"], p["reply"], p["tail"])))
        if detail:
            counts, overall, seen, visits = detail
            print("1-39", dict(counts), "other", dict(overall - counts))
            observations.extend(seen)
            print("first after removing call to output ms",
                  round(service.budgets(visits, row["trace"])[2] / split.MS, 3))
            failed |= bool(overall["full"] or overall["closed"])
    if observations:
        actual = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", HERE / "LookTurn.lean",
                                          *(f"{a},{b}" for a, b, _ in observations)], text=True, timeout=60)
        require(actual.splitlines() == [result for _, _, result in observations], "Lean classification")
    return int(failed)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    parser.add_argument("--reverse", action="store_true")
    parser.add_argument("--pending", action="store_true")
    args = parser.parse_args()
    raise SystemExit(replay(args.file, args.reverse, args.pending))
