"""Replay deadline stages with every admissible server clock origin."""
from bisect import bisect_right
from collections import Counter
from pathlib import Path
from statistics import median
import subprocess
import sys
from unittest.mock import patch

from ..report import native, factors
from .replay import judge
from .capture import ARMS, HERE, PEERS, WAVES, board, diagnostic, require, schedule


def stages(group):
    offsets = group["offsets"]
    require(len(offsets) == WAVES and
            all(type(a) is int and type(b) is int and a <= 0 <= b for a, b in offsets)
            and max(a for a, _ in offsets) == 0, "invalid offset intersection")
    width = min(b for _, b in offsets)
    for lag, span, counts, limits, waiting in zip(
            group["release_lag_ns"], group["wave_ns"], group["progress"],
            offsets, group["waiting"], strict=True):
        require(len(waiting) == counts[3], "missing waiting GET")
        release = lag - group["interval_ns"]
        for record in waiting:
            start, sent, checked, first, dispatch, write, resumed = record
            require(all(type(v) is int for v in record)
                    and release <= start <= sent <= 0 < checked <= release + span
                    and first <= dispatch <= write <= resumed, "invalid marks")
            require(write - checked <= limits[0] and limits[1] <= first - start,
                    "marks contradict wave bounds")
            marks = (first, dispatch, write, resumed)
            lo, hi = bisect_right(marks, 0), bisect_right(marks, width)
            yield (0, width, 0, *marks), lo if lo == hi else 5


def validate(pins, rows):
    def jobs(mode, *, arms):
        require(mode == "confirm" and arms == ARMS, "schedule")
        return schedule()

    with (diagnostic(), patch.object(native.capture, "jobs", jobs),
          patch.object(native.capture, "validate", board.validate)):
        groups = native.validate(pins, rows, arms=ARMS, builds=ARMS[:2])
    results = []
    for g in groups:
        require(g["senders"] == PEERS and not any(p[5] for p in g["progress"]), "sender lanes")
        results.append(list(stages(g)))
    return groups, results


def check_lean(results):
    cases = [case for group in results for case in group]
    data = "".join(" ".join(map(str, row)) + "\n" for row, _ in cases)
    output = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", HERE / "Offset.lean"],
                                     input=data, text=True, timeout=90)
    require(output.splitlines() == [str(k) for _, k in cases], "Lean stage disagreement")
    print(len(cases), "waiting GETs matched Lean")


def report(root):
    pins, rows = factors.read(root / "marks.jsonl")
    with diagnostic():
        if root != HERE:
            require(pins == board.artifacts(root), "different binaries")
        groups, results = validate(pins, rows)
        factors.replay(groups)
    native.capacity.streaks(groups)
    check_lean(results)
    judge(groups)
    widths = [min(b for _, b in g["offsets"]) for g in groups]
    print("offset width ns, min / median / max", min(widths), median(widths), max(widths))
    print("checked including warmup and reuse", sum(PEERS + g["checked"] + g["final_checked"] for g in groups),
          "throttled periods", sum(g["cgroup"]["nr_throttled"] for g in groups))
    print("batch arm, before write / writing / waiting, before input / parsing / app and framing /",
          "write / returned / ambiguous, width ns")
    clients = [p for g in groups for p in g["progress"]]
    print("unreleased / queued / writing / waiting / checked", *[sum(col) for col in zip(*clients, strict=True)][:5])
    episodes = sum((native.capacity.counts(g) for g in groups), Counter())
    print("first / continued / late GETs", episodes["first"], episodes["continued"], episodes["late"])
    totals = Counter(k for cases in results for _, k in cases)
    print("server stages for waiting GETs", *(totals[k] for k in range(6)))
    for row, g, width in zip(rows, groups, widths, strict=True):
        for wave, waiting in enumerate(g["waiting"], 1):
            for _, _, checked, _, _, _, resumed in waiting:
                if checked < resumed - width:
                    print(row["arm"], row["batch"], "wave", wave,
                          "checked ns before server return range", checked, resumed - width, resumed)
    for arm in ARMS:
        totals = Counter()
        for row, g, cases, width in zip(rows, groups, results, widths, strict=True):
            if row["arm"] != arm:
                continue
            gate, queued, writing, waiting, done, _ = map(sum, zip(*g["progress"], strict=True))
            require(gate + queued + writing + len(cases) + done == g["checked"], "incomplete group")
            counts = Counter(k for _, k in cases)
            counts.update(before=gate + queued, writing=writing, waiting=waiting)
            totals.update(counts)
            print(row["batch"], arm, gate + queued, writing, waiting, *(counts[k] for k in range(6)), width)
        print("sum", arm, totals["before"], totals["writing"], totals["waiting"],
              *(totals[k] for k in range(6)))


if __name__ == "__main__":
    report(Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else HERE)
