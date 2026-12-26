"""Replay CPU crossovers. A valid archive may contain failed portable stops."""
import argparse
from collections import Counter
import json
import math
from pathlib import Path
import re
from statistics import median

from .capture import JOBS, plan
from ..contended import TICK_MS
from ..load_results import exact_reads
from ..replay import SECOND, check, ordered, require
from ..stop_results import failed


def verify(row):
    require(row["traced"] is True, "wrong observer")
    jobs = {str(i) for i in range(JOBS)} if row["phase"] == "during" else set()
    require(row["before"].keys() == row["after"].keys() == jobs, "wrong compiler count")
    ticks = row["compiler_ticks"]
    require(ticks.keys() <= jobs and all(type(t) is int and t >= 0 for t in ticks.values()), "compiler ticks")
    if jobs:
        for parity in (0, 1):
            require(any(int(k) % 2 == parity and ticks[k] > 0 for k in ticks), "no compiler progress")

    verdict = row["verdict"]
    origin = row["portable"]["2"]["origin"]
    require(type(origin) is float and math.isfinite(origin), "invalid origin")
    start = round(origin * SECOND)
    ordered(row["begin"], start, row["end"])
    missing = "clock" not in row
    if missing:
        # The portable observer can time out after both resumed reports
        # but before a dump. Do not infer any host outcome or stop time.
        require(set(verdict) == {"error", "type"} and verdict["type"] == "TimeoutError"
                and verdict["error"].startswith("inconclusive: observer resumed ")
                and "during grace deadline" in verdict["error"] and row["end"] >= start + SECOND
                and not {"hold", "writers", "lines", "reads", "start", "observation"}.intersection(row)
                and row["client"].keys() == row["portable"].keys() == {"2", "3"}, "missing trace")
    else:
        reads, lines, clock = row["reads"], row["lines"], row["clock"]
        require(row["hold"] == "none" and clock["frequency"] == SECOND and len(lines) >= 4,
                "controlled hold or incomplete trace")
        ordered(start, row["start"], clock["arm"], clock["armed"],
                *(t for _, t in lines), row["end"])
        ordered(clock["arm"] + SECOND - TICK_MS * 1_000_000, clock["callback"],
                lines[4][1] if len(lines) >= 5 else row["end"])
        require(row["portable"].keys() == reads.keys() and
                row["client"].keys() == reads.keys() - {"1"}, "incomplete read clocks")
    previous = start
    counters = row["before"]
    cpu = wait = 0
    for k, (a, b) in sorted(row["client"].items()):
        stamp = row["portable"][k]
        require(stamp["origin"] == origin and len(stamp["stamps"]) == 2, "changed origin")
        enter, eof = (round(t * SECOND) for t in stamp["stamps"])
        ordered(previous, a[0], enter, eof, b[0], row["end"])
        previous = b[0]
        if not missing:
            read = reads[k]
            ordered(lines[int(k)-2][1], read["resume"], a[0], enter, read["first"], read["last"],
                    read["eof"], eof, b[0], lines[int(k)-1][1])
            require(read["resume"] < a[0] and b[0] < lines[int(k)-1][1], "sample outside read")
        require(cpu <= a[1] <= b[1] and wait <= a[2] <= b[2], "scheduler counters")
        cpu, wait = b[1:]
        # Isolation.fits is a numerical premise. /proc is sampled just
        # before each timestamp, so check the premise on the actual pair.
        require(a[0] + wait - a[2] <= b[0],
                "queue interval does not fit")
        require(stamp["before"].keys() == stamp["after"].keys() == jobs, "missing build sample")
        for job in jobs:
            bounds = [counters[job], stamp["before"][job], stamp["after"][job], row["after"][job]]
            require(all(type(t) is int and t >= 0 for t in bounds) and bounds == sorted(bounds),
                    "build stopped or counter reversed")
        counters = stamp["after"]

    if missing:
        require(previous < start + SECOND, "inconclusive grace check after late body")
        return "inconclusive"
    if "error" in verdict:
        outcome = failed(row, verdict["error"])
        if "observation" in row:
            obs = row["observation"]
            sample = row["portable"][str(obs["writer"])]["stamps"][1]
            require(round((sample - origin) * 1000, 1) == obs["eof_ms"], "wrong failed EOF")
        return outcome
    check(row)
    exact_reads(row, row["start"], [(verdict["stop_ms"], lines[4][1], reads["1"]["resume"])])
    return "passed"


def audit(rows, *, separate=False):
    result = {}
    previous = 0
    for r, (slot, phase, pair, client, server) in zip(rows, plan(), strict=True):
        require((r["slot"], r["phase"], r["pair"]) == (slot, phase, pair), "wrong placement order")
        cpus = r["cpus"]
        require(cpus == rows[0]["cpus"] and len(cpus) == 2 and 0 <= cpus[0] < cpus[1], "CPU pair")
        require(("separate" in r) == separate and (not separate or
                r["separate"] == rows[0]["separate"] > cpus[1]), "compiler placement")
        require(r["affinity"] == dict(client=[cpus[client]], server=[cpus[server]]), "wrong affinity")
        require(r["sha256"] == rows[0]["sha256"] and re.fullmatch("[0-9a-f]{64}", r["sha256"]), "adapter")
        require(previous < r["begin"], "overlapping trials")
        previous = r["end"]
        side = ("client" if client == slot else "server") if phase == "during" else "idle"
        if separate and phase == "during":
            side = "separate"
        result.setdefault(side, []).append((r, verify(r)))
    return result


def report(rows, separate):
    for side, group in audit(rows, separate=separate).items():
        print(side, dict(Counter(outcome for _, outcome in group)))
        metrics = []
        for row, outcome in group:
            if outcome == "inconclusive":
                continue
            start = round(row["portable"]["2"]["origin"] * SECOND)
            a, b = row["client"]["2"]
            metrics.append((row["clock"]["arm"] - start, b[2] - a[2],
                            row["writers"][1]["transport"] - start,
                            row["reads"]["2"]["eof"] - start, row["lines"][1][1] - start))
        print(" ", len(metrics), "complete traces")
        print("  median ms to arm, queued during read 2, transport 2, EOF 2, first report",
              *(round(median(v) / 1e6, 1) for v in zip(*metrics, strict=True)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path, nargs="?", default=Path(__file__).with_name("trials.jsonl"))
    parser.add_argument("--separate", action="store_true")
    args = parser.parse_args()
    report([json.loads(line) for line in args.archive.read_text().splitlines()], args.separate)
