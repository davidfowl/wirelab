"""Replay whole #235 build episodes. A valid record can describe a failed stop."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re
from statistics import median

from .capture import LATE
from .contended import TICK_MS
from .replay import BODY, SECOND, check, ordered, require
from .writer_two import FOLLOWUP, LEVELS, REPEATS

HERE = Path(__file__).parent


def failed(row, error):
    names, times = zip(*row["lines"])
    reads, writers = row["reads"], row["writers"]
    # One partial reply retained all three writer clocks and reports,
    # but no stop line before the pipe deadline. Never infer its stop time.
    require(names[0] == "draining", "missing draining")
    if len(names) == 4:
        require(error.startswith("graceful write length") and row["end"] >= row["start"] + 2 * SECOND,
                "incomplete failed stop")
        bound = row["end"]
    else:
        require(len(names) == 5 and names[-1] == "stopped TimedOut 0", "incomplete failed stop")
        bound = times[4]
    require(set(reads) in ({"2"}, {"2", "3"}), "resumed a paused client")
    require("restart" not in row["verdict"], "restart credit on failure")
    for i, writer in enumerate(writers, 1):
        status = ("written" if writer["written"] else "interrupted") + f" {i}"
        require(status in names[1:4], "report disagrees with task")
        ordered(row["clock"]["arm"], writer["transport"], writer["returning"], writer["observed"],
                writer["printing"], writer["printed"], bound)
        ordered(writer["printing"], times[names.index(status)])
        if writer["written"]:
            require(writer["sent"] == 1 and writer["cancelled"] == 0, "invalid success")
        if not writer["sent"]:
            require(writer["cancelled"] == 1, "missing cancellation")
        if str(i) not in reads:
            require(writer["sent"] == writer["written"] == 0 and writer["cancelled"] == 1,
                    "paused writer completed")
    for key, read in reads.items():
        n = int(key)
        ordered(times[n-2], read["resume"], read["first"], read["last"], read["eof"], times[n-1])
        ordered(writers[n-1]["returning"], read["eof"])
    if "3" in reads:
        require(names[1] == "written 2" and reads["2"]["bytes"] == BODY, "early reader 3")
    if error == LATE:
        require(names[2] == "written 3" and reads["3"]["bytes"] == BODY, "missing late success")
        # A preemption between the final read and deadline check can
        # consume time too. These archived late cases already crossed it.
        ordered(row["start"] + SECOND, times[2])
        return "late"

    observation = row["observation"]
    n = observation["writer"]
    require(n == max(map(int, reads)) and observation["grace_ms"] == 1000, "wrong failed writer")
    read = reads[str(n)]
    # The portable stopwatch starts before our send marker. Its EOF is
    # sampled after Progress sees EOF and rounded to tenths of a millisecond.
    observed = observation["eof_ms"]
    require((read["eof"] - row["start"]) / 1e6 <= observed + 0.051, "portable EOF before read")
    size = read["bytes"]
    require(size == observation["received_bytes"] and 0 < size <= BODY, "wrong prefix")
    if size < BODY:
        require(0 <= observation["draining_ms"] <= observation["resume_ms"] <= observed,
                "portable reader order")
        require(error == f"graceful write length expected {BODY}, got {size}", "wrong short verdict")
        ordered(row["start"] + SECOND, read["eof"])
        return f"partial {n}"
    require(error == f"host control expected b'written {n}', got b'{names[n-1]}'"
            and names[n-1] != f"written {n}", "wrong mismatch")
    require([line for line, _ in observation["reports"]] == list(names[n-1:]), "wrong report tail")
    for (_, ms), t in zip(observation["reports"], times[n-1:], strict=True):
        require(observed <= ms and (t - row["start"]) / 1e6 <= ms + 0.051, "portable report order")
        observed = ms
    return f"order {n}"


def audit(rows, followup, *, incomplete=False):
    levels = FOLLOWUP if followup else LEVELS
    if incomplete:
        require(followup and len(rows) == REPEATS, "expected only the interrupted control block")
    else:
        require(len(rows) == len(levels) * REPEATS, "incomplete series")
    counts = Counter()
    for i, row in enumerate(rows):
        block, index = divmod(i, REPEATS)
        count = levels[block]
        require((row["block"], row["index"], row["builds"]) == (block, index, count), "trial order")
        require(row["sha256"] == rows[0]["sha256"] and re.fullmatch("[0-9a-f]{64}", row["sha256"]),
                "changed adapter")
        jobs = {str(j) for j in range(count)}
        require(row["before"].keys() == row["after"].keys() == jobs and
                all(0 <= row["before"][k] <= row["after"][k] for k in jobs), "build loop ended")
        if followup:
            ticks = row["compiler_ticks"]
            require(ticks.keys() <= jobs and all(v >= 0 for v in ticks.values()), "compiler ticks")
            if count:
                for parity in (0, 1):
                    require(any(int(k) % 2 == parity and v > 0 for k, v in ticks.items()), "no compiler progress")
        require("clock" in row and row["hold"] == "none", "missing clocks or controlled order")
        clock = row["clock"]
        require(clock["frequency"] == SECOND, "incompatible clocks")
        ordered(row["begin"], row["start"], clock["arm"], clock["armed"],
                *(t for _, t in row["lines"]), row["end"])
        require(len(row["lines"]) >= 4, "missing writer reports")
        bound = row["lines"][4][1] if len(row["lines"]) > 4 else row["end"]
        ordered(clock["arm"] + SECOND - TICK_MS * 1_000_000, clock["callback"], bound)
        if i:
            ordered(rows[i-1]["end"], row["begin"])
        require(row["client"].keys() == row["reads"].keys() - {"1"}, "missing client clocks")
        for k, (a, b) in row["client"].items():
            read = row["reads"][k]
            ordered(read["resume"], a[0], read["first"], read["eof"], b[0], row["lines"][int(k)-1][1])
            require(all(0 <= a[j] <= b[j] for j in (1, 2)), "scheduler counters")
        error = row["verdict"].get("error")
        if error:
            outcome = failed(row, error)
        else:
            check(row)
            outcome = "pass"
        if len(row["lines"]) == 4:
            outcome += " (stop unobserved)"
        counts[count, outcome] += 1
    return counts


def load(followup):
    path = HERE / ("followup.jsonl" if followup else "first.jsonl")
    return list(map(json.loads, path.read_text().splitlines()))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--first", type=Path)
    parser.add_argument("--followup", type=Path)
    args = parser.parse_args()
    if args.first or args.followup:
        for followup, path in enumerate((args.first, args.followup)):
            if path:
                print(audit(list(map(json.loads, path.read_text().splitlines())), bool(followup)))
        raise SystemExit(0)
    partial = list(map(json.loads, (HERE / "incomplete.jsonl").read_text().splitlines()))
    print("Interrupted series, controls only", audit(partial, True, incomplete=True))
    for followup in (False, True):
        rows = load(followup)
        print(audit(rows, followup))
        for n in sorted({r["builds"] for r in rows}):
            peers = [r for r in rows if r["builds"] == n]
            waits = [b[2] - a[2] for r in peers for a, b in [r["client"]["2"]]]
            print(n, "builds, reader 2 median runnable wait (ms)", round(median(waits) / 1e6, 1))
