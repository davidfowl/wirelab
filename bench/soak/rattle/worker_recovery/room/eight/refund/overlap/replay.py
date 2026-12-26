"""Reconcile the five credit reads with the reported worker totals."""
import argparse
from itertools import pairwise
from pathlib import Path
import subprocess
from unittest.mock import patch

from bench.soak import run
from .....burst.replay import verify as verify_trial
from .....long_run.replay import add_metrics, growth, rollup
from .....report import require
from ....replay import data
from .measure import CREDIT, HERE, ORDER, PLAN_BY_WORK, SLOTS, WAVES, check_counts, counts, policy, schedule

COLUMNS = [f"{key}_{i}" for i in range(SLOTS) for key in counts.FIELDS]
TIMES = ("initial_ns", "batch_ns", "pair_ns", "single_ns", "elapsed_ns")


def waves(row, batch):
    require(len(batch) == WAVES, "wave count")
    final = 1 if row["work"].endswith("_tiny") else run.LARGEST
    for j, wave in enumerate(batch):
        require(wave["wave"] == j and all(wave[k] == row[k] for k in ("work", "build", "start", "period")),
                "wave identity")
        require(tuple(wave[k] for k in ("grants", "echoes", "markers", "size", "final_size"))
                == (SLOTS, run.STEADY, SLOTS, run.LARGEST, final), "wrong final body or counts")
        require(tuple(wave[k] for k in ("same", "stable", "replaced", "idle", "hits")) ==
                (SLOTS + run.STEADY + 1, run.STEADY + 1, 0, -1, -1), "unexpected socket change")
        require(all(wave[f"free_{k}"] == n * run.LARGEST for k, n in enumerate(CREDIT)), "credit sequence")
        require(0 < wave["initial_ns"] and all(wave[a] < wave[b] for a, b in pairwise(TIMES)),
                "credit observation order")
        require(wave["after_kib"] > 0, "empty wave observation")
    require(max(w["after_kib"] for w in batch) == row["wave_peak_kib"], "wave peak")
    require(sum(w["elapsed_ns"] for w in batch) <= row["span_ns"], "wave duration")
    # Each of the three windows contains 20 GETs and a final credit read.
    windows = sorted(w["batch_ns"] - w["initial_ns"] for w in batch)
    require(row["p99_ms"] == row["slowest_ms"] and row["p99_ms"] * 1e6 <= windows[2] + 5000
            and row["p50_ms"] * 1e6 <= windows[1] + 5000, "GETs outside window")


def counters(rows, cases, *, carry=False):
    previous = dict.fromkeys(COLUMNS, 0)
    for row in rows:
        reference = "last" if carry else "baseline"
        require(row["build"] in (reference, *counts.ARMS), "wrong comparison arm")
        if row["build"] == "baseline":
            require(all(row[k] == -1 for k in ["trim", *COLUMNS]), "instrumented baseline")
            continue
        trim = row["build"] == "trim" or (carry and row["build"] == "last")
        require(row["trim"] == int(trim), "wrong cleanup mode")
        tiny_last = row["work"].endswith("_tiny")
        # Only the new trim arm remembers the six full batch returns.
        enabled = trim and (not tiny_last or (carry and row["build"] == "trim"))
        full_total = tiny_total = last_total = extra_min = 0
        for i in range(SLOTS):
            n, size, slots, refunds, last, calls = (
                row[f"{k}_{i}"] - previous[f"{k}_{i}"] for k in counts.FIELDS)
            full, remainder = divmod(size - n, run.LARGEST - 1)
            tiny = n - full
            require(n == refunds and 0 <= full <= n and not remainder, "worker body count")
            require(slots == full * run.LARGEST + 8 * tiny, "worker capacities")
            require(tiny <= WAVES and full <= 2 * (WAVES - tiny), "worker occupancy")
            # A worker waiting for the tiny body misses both grants.
            # Otherwise it can take one batch slot and one extra per wave.
            batch_slots = WAVES - tiny
            if tiny_last:
                extra_min += max(0, full - batch_slots)
                require(last == tiny, "wrong tiny final refund")
            else:
                require(full - last <= batch_slots, "too many batch slots")
                require(0 <= last <= min(batch_slots, full), "ineligible final refund")
            require(calls == (last if enabled else 0), "wrong release count")
            cases.append((f"{n},{size},{slots}", f"{full} {tiny}"))
            full_total += full
            tiny_total += tiny
            last_total += last
        require((full_total, tiny_total, last_total) == (7 * WAVES, WAVES, WAVES), "period totals")
        require(extra_min <= WAVES, "too many extra uploads")
        previous = row


def verify(attempts, samples, events, ordinary, diagnostic, *, reverse=False, lean=False, carry=False):
    require(ordinary != diagnostic and all(len(d) == 64 and bytes.fromhex(d).hex() == d
            for d in (ordinary, diagnostic)), "binary digests")
    require(SLOTS == 8 and WAVES == 3 and run.STEADY == 20 and run.BUDGET == 8 * run.LARGEST == 32 << 20
            and CREDIT == (1, 7, 6, 7, 8), "workload changed")
    require(len(attempts) == len(ORDER) and len(samples) == 3 * len(ORDER)
            and len(events) == WAVES * len(samples), "incomplete series")
    previous = 0
    results, cases = [], []
    for i, (work, build) in enumerate(schedule(reverse, carry)):
        a = attempts[i]
        require((a["start"], a["work"], a["build"], a["workers"]) == (i, work, build, SLOTS),
                "start order")
        require(a["sha256"] == (ordinary if build in ("baseline", "last") else diagnostic), "wrong executable")
        require(previous < a["begin_ns"] < a["end_ns"], "overlapping starts")
        previous = a["end_ns"]
        lifetime = a["end_ns"] - a["begin_ns"]
        rows = samples[3 * i:3 * i + 3]
        counters(rows, cases, carry=carry)
        # Baseline has no counter route. Validate the sentinel above, then
        # apply the existing nonnegative measurement checks to actual fields.
        measured = [{k: v for k, v in row.items() if k != "trim" and k not in COLUMNS}
                    for row in rows] if build == "baseline" else rows
        with patch.object(run, "WORKERS", SLOTS):
            result = verify_trial(measured, a, work_plan=PLAN_BY_WORK, check_counts=check_counts)
        for j, row in enumerate(rows, 3 * i):
            require((row["workers"], row["threads"], row["sockets"], row["cut"], row["reset"])
                    == (SLOTS, SLOTS + 2, 2, 0, 0), "resource counts")
            require(row["virtual_kib"] >= row["rss_kib"], "virtual memory")
            waves(row, events[j * WAVES:(j + 1) * WAVES])
        result.update(growth([r["quiet_kib"] for r in rows]))
        result.update(rollup(rows))
        add_metrics(result, a, rows)
        require(result["active_ns"] + 6_000_000_000 <= lifetime
                and max(result["driver_ns"], result["queued_ns"]) <= lifetime, "clock bounds")
        require(a["quiet_over"] == result["quiet_over"], "lost quiet excess")
        peak = max(result["high"], result["quiet_rollup_kib"])
        empty = rows[0]["empty_kib"]
        require(result["ceiling_kib"] == empty + 36 * 1024, "peak allowance")
        result.update(peak=peak, over_plan=int(peak > result["ceiling_kib"]),
                      over64=int(peak > empty + 65536))
        results.append(result)
    if lean:
        output = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", HERE / "Mixed.lean",
                                          *(arg for arg, _ in cases)], text=True)
        require(output.splitlines() == [expected for _, expected in cases], "Lean worker reconstruction")
        if carry:
            policy.check_lean(events)
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--reverse", action="store_true")
    parser.add_argument("--lean", action="store_true")
    parser.add_argument("--carry", action="store_true")
    parser.add_argument("--ordinary")
    parser.add_argument("--diagnostic")
    args = parser.parse_args()
    old, new = (HERE.parent, policy.HERE) if args.carry else (HERE.parents[2], HERE.parent)
    ordinary = (old / "sha256").read_text().strip() if args.ordinary is None else args.ordinary
    diagnostic = (new / "sha256").read_text().strip() if args.diagnostic is None else args.diagnostic
    trials = verify(*data(args.folder), ordinary, diagnostic,
                    reverse=args.reverse, lean=args.lean, carry=args.carry)
    keys = ("start", "work", "build", "first_kib", "quiet", "growth", "peak", "ceiling_kib",
            "cold_miss", "over_plan", "over64", "cpu_us", "p99_ms", "driver_ns", "queued_ns")
    print(*keys)
    for trial in trials:
        print(*(trial[k] for k in keys))
