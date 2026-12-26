"""Reconcile observed calls and held credit with both native refund policies."""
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
from .measure import ARMS, CREDIT, HERE, ORDER, PLAN_BY_WORK, SLOTS, WAVES, check_counts, counts

COLUMNS = [f"{key}_{i}" for i in range(SLOTS) for key in counts.FIELDS]
TIMES = ("initial_ns", "batch_ns", "pair_ns", "single_ns", "bridge_ns", "elapsed_ns")
PROOFS = {"carry": HERE.parent / "carry/Carry.lean", "interval": HERE / "Interval.lean"}


def digest_pins():
    return {name: (folder / "sha256").read_text().strip()
            for name, folder in zip(ARMS, (HERE.parents[2], HERE.parent / "carry", HERE), strict=True)}


def steps(batch, build, cases):
    """Project a period. The six concurrent full returns have identical inputs."""
    limit, capacity = run.LARGEST, run.BUDGET
    radix = 8 if build == "interval" else 2
    free, pending = capacity, 0
    for j, wave in enumerate(batch):
        # Grant, tiny refund, full refund. One tiny grant crosses each boundary.
        phases = ([0] * (7 if j == 0 else 6), [2] * 6, [0], [2], [0] if j < 2 else [], [1])
        calls = []
        for index, ops in enumerate(phases):
            selections = 0
            for op in ops:
                raw = radix * free + pending
                free += limit if op else -limit
                if op == 2:
                    pending = pending + 1 if radix == 8 else 1
                if pending and (free == capacity or pending == 8):
                    selections += 1
                    pending = 0
                    call = 1
                else:
                    call = 0
                cases.append((f"{capacity},{raw},{limit},{op}", f"{radix * free + pending} {call}"))
            calls.append(selections)
            require(0 <= free <= capacity and wave[f"free_{index}"] == free, "projected balance")
        require(calls[3] == 0 and calls[5] == int(j == 2), "unexpected tail")
        yield calls[1], calls[5]
    require((free, pending) == (capacity, 0), "unsettled period")


def delta(before, after, batch, final, calls):
    """Check workers, including who received the sole remaining tiny body."""
    workers = set()
    tiny = None
    releases = 0
    for i in range(SLOTS):
        n, size, slots, refunds, last, released = (
            after[f"{key}_{i}"] - before[f"{key}_{i}"] for key in counts.FIELDS)
        require(0 <= n <= 1 and n == refunds, "worker overlap or missing refund")
        small = size == 1
        require((size, slots) == ((1, 8) if small else (n * run.LARGEST, n * run.LARGEST))
                and int(small) <= n, "collection size or capacity")
        if n:
            workers.add(i)
        if small:
            require(tiny is None and not batch, "unexpected tiny body")
            tiny = i
        require(last == int(final and small), "wrong restoration worker")
        require(0 <= released <= n and (batch or released == last), "wrong cleanup worker")
        releases += released
    require(len(workers) == (6 if batch else 2) and batch == (tiny is None), "phase totals")
    require(releases == calls, "wrong cleanup count")
    return workers, tiny


def ledger(row, batch, previous, cases):
    build = row["build"]
    if build == "baseline":
        for record, prefix in [(row, "")] + [(w, p) for w in batch for p in ("batch_", "")]:
            require(all(record[prefix + k] == -1 for k in ["trim", *COLUMNS]), "ordinary counters")
        return
    held = None
    for j, (wave, (early, tail)) in enumerate(zip(batch, steps(batch, build, cases[build]), strict=True)):
        require(row["trim"] == wave["trim"] == wave["batch_trim"] == 1, "disabled cleanup")
        mid = {key: wave["batch_" + key] for key in COLUMNS}
        workers, _ = delta(previous, mid, True, False, early)
        _, tiny = delta(mid, wave, False, j == 2, tail)
        # The tiny grant spans the six full requests. Consecutive tiny
        # grants overlap while the old worker still waits for its bytes.
        require(tiny not in workers and tiny != held, "busy worker reused")
        held = tiny
        previous = wave
    require(all(row[k] == previous[k] for k in COLUMNS), "settle counters changed")


def waves(row, batch):
    for j, w in enumerate(batch):
        require(w["wave"] == j and all(w[k] == row[k] for k in ("work", "build", "start", "period")),
                "wave identity")
        require(tuple(w[k] for k in ("grants", "echoes", "markers", "size", "final_size"))
                == (9 - j, run.STEADY, SLOTS, run.LARGEST, 1), "wave shape")
        require(tuple(w[k] for k in ("same", "stable", "replaced", "idle", "hits"))
                == (29, 21, 0, -1, -1), "socket turnover")
        require(all(w[f"free_{k}"] == n * run.LARGEST for k, n in enumerate(CREDIT[j])), "credit sequence")
        require(0 < w["initial_ns"] and all(w[a] < w[b] for a, b in pairwise(TIMES)), "probe order")
        require(min(w["mid_kib"], w["after_kib"]) > 0, "missing RSS")
    require(max(max(w["mid_kib"], w["after_kib"]) for w in batch) == row["wave_peak_kib"], "wave peak")
    require(sum(w["elapsed_ns"] for w in batch) <= row["span_ns"], "wave duration")
    windows = sorted(w["batch_ns"] - w["initial_ns"] for w in batch)
    require(row["p99_ms"] == row["slowest_ms"] and row["p99_ms"] * 1e6 <= windows[2] + 5000
            and row["p50_ms"] * 1e6 <= windows[1] + 5000, "GET outside batch")


def verify(attempts, samples, events, pins, *, reverse=False, lean=False):
    require(set(pins) == set(ARMS) and len(ORDER) == 6, "comparison arms")
    results, cases = verify_series(attempts, samples, events, pins, ORDER, reverse)
    if lean:
        for name, path in PROOFS.items():
            output = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", path,
                                              *(arg for arg, _ in cases[name])], text=True)
            require(output.splitlines() == [answer for _, answer in cases[name]], "Lean projection")
    return results


def verify_series(attempts, samples, events, pins, order, reverse):
    require(len(set(pins.values())) == len(pins) and all(len(d) == 64 and bytes.fromhex(d).hex() == d
                                               for d in pins.values()), "binary digests")
    require(SLOTS == 8 and WAVES == 3 and run.STEADY == 20 and run.BUDGET == 8 * run.LARGEST == 32 << 20
            and run.GROWTH == 1.1 and run.SLOWEST == 2, "workload changed")
    require(len(attempts) == len(order) and len(samples) == 3 * len(order)
            and len(events) == 9 * len(order), "incomplete series")
    end = 0
    results, cases = [], {name: [] for name in PROOFS}
    for i, (work, build) in enumerate(order[::-1] if reverse else order):
        a = attempts[i]
        require((a["start"], a["work"], a["build"], a["workers"]) == (i, work, build, SLOTS), "start order")
        require(a["sha256"] == pins[build], "wrong executable")
        require(end < a["begin_ns"] < a["end_ns"], "overlapping starts")
        end = a["end_ns"]
        lifetime = end - a["begin_ns"]
        rows = samples[3 * i:3 * i + 3]
        previous = dict.fromkeys(COLUMNS, 0)
        for j, row in enumerate(rows, 3 * i):
            require((row["workers"], row["threads"], row["sockets"], row["cut"], row["reset"])
                    == (SLOTS, SLOTS + 2, 2, 0, 0), "resource counts")
            require(row["virtual_kib"] >= row["rss_kib"], "virtual memory")
            batch = events[j * WAVES:(j + 1) * WAVES]
            waves(row, batch)
            ledger(row, batch, previous, cases)
            previous = row
        measured = [{k: v for k, v in row.items() if k != "trim" and k not in COLUMNS}
                    for row in rows] if build == "baseline" else rows
        with patch.object(run, "WORKERS", SLOTS):
            result = verify_trial(measured, a, work_plan=PLAN_BY_WORK, check_counts=check_counts)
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
    return results, cases


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--reverse", action="store_true")
    parser.add_argument("--lean", action="store_true")
    pins = digest_pins()
    for arm in ARMS:
        parser.add_argument("--" + arm, default=pins[arm], help="expected SHA-256")
    args = parser.parse_args()
    results = verify(*data(args.folder), {arm: vars(args)[arm] for arm in ARMS},
                     reverse=args.reverse, lean=args.lean)
    keys = ("start", "work", "build", "first_kib", "quiet", "growth", "peak", "ceiling_kib",
            "cold_miss", "over_plan", "over64", "cpu_us", "p99_ms", "driver_ns", "queued_ns")
    print(*keys)
    for result in results:
        print(*(result[k] for k in keys))
