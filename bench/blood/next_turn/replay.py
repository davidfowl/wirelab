"""Keep every deadline miss and separate notice spacing from refill spacing."""
from pathlib import Path
import subprocess
import sys

from ..public_refill import replay as old
from .build import BOTH, HOLDS, PLAIN
from .capture import PHASES, points, require

HERE = Path(__file__).parent
pair, MS = old.pair, old.MS
PINS = {
    PLAIN: "b2590bd477da4250d1b530fc47a8ab8c9ffd21f77e24a055507f2884c414d480",
    "pair_none_trace": "10d12626df56d50815915daf89e5d2dae631812969b295fa60faf219ccc3bc76",
    "pair_scan_trace": "1dfabf749fb40b9fd4efb479c7e80601b99e24460102681c56daa0f19eace676",
    "pair_fill_trace": "0c0b513e37e743cc2ded350469547618af50d05328c5d0273258d49897413973",
    BOTH: "49e1343902591640afe403b114f6c267f766f446d0a8111c10b7b42d678dbee9",
}


def intervals(row, schedule):
    arrivals = pair.accepted(row["events"])
    workers = {(e[1], e[2]): e[3] for e in row["events"] if e[0] == "W"}
    warm = row["start"] - row["idle_ns"]
    require(workers[tuple(arrivals[0][:2])] <= warm, "startup after warmup")
    ends = [a[-1] for a in arrivals[2:9]] + [warm]
    for owner, end in zip(arrivals[1:9], ends, strict=True):
        require(workers[tuple(owner[:2])] <= end, "late incumbent worker")
    accepts = arrivals[9:]
    turns = [e[1] for e in row["events"] if e[0] == "T"]
    wakes = {e[1]: e[-1] for e in row["events"] if e[0] == "P"}
    scan, fill = HOLDS[row["policy"]]
    times = []
    for accept, turn, (_, finished, following, due, _) in zip(
            accepts[:-1], turns[:-1], schedule, strict=True):
        began, woke = accept[1], wakes[turn]
        require(finished - began >= 35*MS*fill, "refill interval")
        require(following - max(due, woke) >= 35*MS*scan, "post-poll interval")
        times.append((began, finished, woke, following))
    return schedule[0][0], accepts[-1][-1], times


def bounds(first, last, times):
    require(len(times) == 7, "seven gaps required")
    # Independent calculation in the capture clock. Never add both full
    # intervals to the same deadline. Either can overlap the other.
    notice = previous = first
    turn = first + 50*MS
    scan = fill = first + 750*MS
    for began, finished, woke, following in times:
        delay = following - max(previous + 100*MS, woke)
        hold = finished - began
        scan += delay
        fill += hold
        end = turn + hold
        notice = max(notice + 100*MS, end) + delay
        turn = max(notice + 50*MS, end + 100*MS)
        previous = following
    require(max(scan, fill) <= turn <= last, "lower bound")
    return scan, fill, turn


def prove(cases):
    data = "".join(" ".join(map(str, (n, last, *(t for gap in times for t in gap)))) + "\n"
                   for n, last, times in cases)
    output = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", HERE/"Clocks.lean"],
                                     input=data, text=True, timeout=90)
    for case, line in zip(cases, output.splitlines(), strict=True):
        require(tuple(map(int, line.split())) == bounds(*case), "Lean disagrees")


def check(row, point, pins, schedules, waits):
    name, phase, paused = point
    require("error" not in row and len(row["stamps"]) == 8, "incomplete burst")
    require((row["slots"], row["waiting"]) == (8, 8) and row["phase"] == phase and
            row["paused"] is paused and row["idle_ns"] >= (300+phase)*MS, "wrong setup")
    late = pair.wake.verify(row, (0, 8, 8, "whole", name), pins.copy())
    if name == PLAIN:
        require(not row["events"] and not row["kernel"], "unexpected instrumentation")
        return late, None
    require(len(row["kernel"]) == 8, "missing arrival")
    schedule = []
    pair.trace(row, schedule, waits)
    schedules.extend(schedule)
    return late, intervals(row, schedule)


def review(folder=HERE):
    cases, schedules, waits, misses = [], [], [], []
    print("order phase policy | scan fill combined before-accept kernel-low verified (ms)")
    for order in ("delay", "repeat", "first", "reverse"):
        historical = order in ("delay", "repeat")
        path = (old.HERE if historical else folder)/f"{order}.jsonl"
        series = [(BOTH, phase, False) for phase in PHASES] if historical else points(order)
        for row, point in zip(pair.read(path), series, strict=True):
            late, case = check(row, point, {BOTH: old.DELAY} if historical else PINS, schedules, waits)
            name, phase, _ = point
            if late:
                misses.append((order, phase, name, [i+1 for i in late]))
            a, _, c = row["stamps"][-1]
            values = ["-"] * 5
            if case:
                cases.append(case)
                start = row["start"] + a
                values = [f"{(t-start)/MS:.3f}" for t in (*bounds(*case), case[1], row["kernel"][-1][0])]
            print(order, phase, name, "|", *values, f"{(c-a)/MS:.3f}")
    prove(cases)
    pair.prove(schedules)
    pair.wake.poll.prove(waits)
    print(len(cases), "traces,", len(schedules), "gaps,", len(waits), "polls")
    return misses


if __name__ == "__main__":
    failures = review(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE)
    for failure in failures:
        print("FAIL", *failure)
    sys.exit(int(bool(failures)))
