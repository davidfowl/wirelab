"""Replay raw timestamps, direct socket identities and accepted watcher histories."""
from pathlib import Path
import subprocess
import sys

from ...replay import check_run, ordered, read
from ...run import passed
from .. import controls as wide
from ..traffic.replay import check_build
from . import controls
from .run import CASES, MS, ORDER, SETTLE, SLOTS, WINDOW, require

HERE = Path(__file__).parent


def audit(row):
    arrivals, exits = row["arrivals"], row["departures"]
    a = d = previous = 0
    for due, delta in CASES[row["case"]]:
        for _ in range(abs(delta)):
            if delta > 0:
                begin, sent, end = arrivals[a]
                ordered([begin, sent, end, row["elapsed_ns"]])
                require(end - begin < WINDOW, "missed deadline")
                a += 1
            else:
                begin, sent = exits[d]
                d += 1
            ordered([max(previous, due * MS, 1), begin, sent, row["elapsed_ns"]])
            previous = sent
    require((a, d) == (len(arrivals), len(exits)), "changed pressure")
    last = max([previous] + [end for _, _, end in arrivals])
    require(last + int(SETTLE * 1e9) <= row["elapsed_ns"], "missing settle time")
    lost = len(row["closed"])
    require(row["closed"] == list(range(lost)) and lost + d <= SLOTS, "wrong original")
    require(row["served"] == SLOTS - d - lost + a, "missing survivor")
    require(0 <= row["served"] <= SLOTS, "impossible live count")
    require(max(row["server_ns"], row["client_ns"]) <= row["elapsed_ns"] + MS,
            "CPU exceeds one pinned core")
    require(len(row["pss_kib"]) == 2 and min(*row["pss_kib"], row["peak_kib"],
            row["server_ns"], row["client_ns"]) > 0, "missing costs")
    if row["policy"] != "current":
        require(lost <= a, "excess retirement")


def history(row):
    owners = row["owners"]
    require(sorted(owners) == list(range(SLOTS)), "bad warmup")
    free, retired, departed, admits = set(), [], set(), []
    events = [(stamp, "S") for stamp, _, _ in row["arrivals"]]
    places = {owners[SLOTS - 1 - i]: begin for i, (begin, _) in enumerate(row["departures"])}
    previous = 0
    for kind, slot, stamp in row["events"]:
        require(type(slot) is int and 0 <= slot < SLOTS, "invalid slot")
        require(type(stamp) is int and previous < stamp <= row["elapsed_ns"], "unordered slot event")
        previous = stamp
        events.append((stamp, kind))
        if kind == "A":
            require(slot in free, "admission into occupied slot")
            free.remove(slot)
            admits.append(stamp)
        else:
            require(slot not in free, "release of vacant slot")
            free.add(slot)
            if kind == "R":
                retired.append(slot)
            else:
                require(kind == "D" and slot in places and slot not in departed
                        and stamp >= places[slot], "wrong departure")
                departed.add(slot)
    require(departed == set(places), "missing departure")
    require(retired == [owners[i] for i in row["closed"]], "wrong retirement")
    # The registration probe has no remote port. Replies can finish out of
    # order, but k completed replies always require at least k admissions.
    replies = sorted(end for _, _, end in row["arrivals"])
    require(len(admits) == len(replies), "missing or extra admission")
    require(all(a <= r for a, r in zip(admits, replies)), "reply before registration")
    return "".join(kind for _, kind in sorted(events))


def lean(words):
    run = subprocess.run(["lean", "-DwarningAsError=true", "--run", HERE / "Peak.lean", *words],
                         text=True, capture_output=True, check=True)
    return [tuple(map(int, line.split())) for line in run.stdout.splitlines()]


def review(path):
    builds = {}
    rows = read(path / "departures.jsonl")
    points = [(i, policy, case) for i, policy in enumerate(ORDER) for case in CASES]
    for row, (block, name, case) in zip(rows, points, strict=True):
        check_build(row, name, builds)
        require((row["block"], row["case"]) == (block, case), "wrong trial")
        audit(row)
    traces = [row for row in rows if row["policy"] == "instrumented"]
    words = [history(row) for row in traces]
    for row, (retired, peak) in zip(traces, lean(words), strict=True):
        require(retired == len(row["closed"]) and peak <= retired <= peak + 1, "retirement bound")
    cases = []
    for file, schedule in (("wide-controls", wide.schedule("wide")), ("controls", controls.points())):
        for row, point in zip(read(path / f"{file}.jsonl"), schedule, strict=True):
            check_run(row, point, builds)
            cases.append(row)
    require(len(set(builds.values())) == 4, "expected four distinct builds")
    return rows, words, cases


if __name__ == "__main__":
    rows, words, checks = review(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE)
    for block, name in enumerate(ORDER):
        group = [r for r in rows if r["block"] == block]
        waits = [end - start for r in group for start, _, end in r["arrivals"]]
        print(block, name, "closures", [len(r["closed"]) for r in group], "arrivals", len(waits),
              "worst ms", max(waits) / MS, "server ms", sum(r["server_ns"] for r in group) / MS,
              "client ms", sum(r["client_ns"] for r in group) / MS,
              "peak KiB", max(r["peak_kib"] for r in group))
    print("event order", words)
    print("missed controls", [(r["policy"], r["case"]) for r in checks if not passed(r["case"], r)])
