"""Reconcile raw held-upload trials, including failed resource checks."""
import argparse
from pathlib import Path
from statistics import median
import subprocess

from .. import run
from ..rattle.worker_recovery.progress import overlap
from ..rattle.worker_recovery.report import read, require
from ..rattle.worker_recovery.room.eight.refund.interval import replay as interval
from .capture import FILES, SERVERS, schedule

HERE = Path(__file__).parent
SIZES = dict(periods=3, waves=9, windows=9, bodies=54, gets=180)


def boundaries(row, windows, bodies, gets):
    """Use only client observations. No unmodified server emits dispatch clocks."""
    overlap.verify(gets, windows, bodies)
    require(row["begin_ns"] <= windows[0]["trigger"] <= windows[-1]["done"] <= row["end_ns"],
            "outside trial")
    for turn, window in enumerate(windows):
        batch = bodies[6 * turn:6 * (turn + 1)]
        group = gets[20 * turn:20 * (turn + 1)]
        require(window["trigger"] <= window["released"] <= window["received"], "release order")
        for g in group:
            require(g["scheduled"] <= g["entered"] <= g["submitted"] <= g["header"] <= g["complete"]
                    and g["entered"] < g["complete"], "GET timestamps")
        last = max(g["complete"] for g in group)
        for b in batch:
            require(b["start"] <= b["paused"] <= window["released"]
                    and last <= b["resumed"] <= b["finish"], "hold")
        pairs = [(b["paused"], b["resumed"]) for b in batch]
        pairs += [(g["entered"], g["complete"]) for g in group]
        yield " ".join(str(n) for pair in pairs for n in pair)


def period_bounds(start, samples, windows):
    # Active durations have no absolute start timestamps. Find the earliest
    # possible placement that contains the three waves and follows the
    # previous quiet interval. Any later choice leaves less time downstream.
    earliest = start["begin_ns"]
    for i, row in enumerate(samples):
        first, _, last = windows[3 * i:3 * i + 3]
        duration = row["active_ns"]
        begin = max(earliest, last["done"] - duration)
        require(begin <= first["trigger"] and last["done"] - first["trigger"] <= row["span_ns"],
                "period bounds")
        # run.quiet waits at least two seconds, including after the last period.
        earliest = begin + duration + 2_000_000_000
    require(earliest <= start["end_ns"], "quiet duration")


def period_metrics(name, samples, waves, gets):
    first = samples[0]
    ceiling = run.PLAN_KIB[name](first["empty_kib"])
    misses = 0
    for period, row in enumerate(samples):
        require((row["server"], row["period"]) == (name, period), "period")
        require(row["empty_kib"] == first["empty_kib"] and row["ceiling_kib"] == ceiling, "limit")
        require((row["served"], row["steady_min"], row["steady_max"], row["free"]) ==
                (108, 3, 3, run.BUDGET), "missing progress or credit")
        require(all(row[k] == 0 for k in ("errors", "refused", "reset", "cut")), "traffic error")
        require(min(row[k] for k in ("active_ns", "server_cpu_ns", "client_cpu_ns", "quiet_kib",
                                    "quiet_rollup_kib", "samples", "threads", "sockets")) > 0, "sampling")
        require(0 < row["gap_ns"] <= row["span_ns"] <= row["active_ns"], "sampling duration")
        for k, spare in (("threads", run.POOL_THREADS[name]), ("sockets", 0)):
            misses += row[k] > first[k] + spare
        batch = waves[3 * period:3 * (period + 1)]
        interval.waves(dict(**row, work=batch[0]["work"], build="baseline"), batch)
        elapsed = sorted((g["complete"] - g["entered"]) / 1e9
                         for g in gets if g["period"] == period)
        for k, rank in (("p50_ms", 30), ("p99_ms", 59), ("slowest_ms", 59)):
            require(row[k] == round(elapsed[rank] * 1000, 2), "latency")
        misses += elapsed[-1] > run.SLOWEST
    half = len(samples) // 2
    baseline = max(r["quiet_kib"] for r in samples[:half])
    growth = max(r["quiet_kib"] for r in samples[half:]) > baseline * run.GROWTH
    original = max(r[k] for r in samples for k in ("peak_kib", "quiet_kib", "before_settle_kib"))
    peak = max(original, *(r[k] for r in samples for k in (
        "rss_kib", "hwm_kib", "rollup_kib", "quiet_rollup_kib", "wave_peak_kib")))
    return misses + growth + (original > ceiling), growth, peak, peak > ceiling


def section(trial, batch, key, field, offset):
    """Keep absolute timestamps and rebase only the expected sequence number."""
    width = SIZES[key]
    rows = trial[key][batch * width:(batch + 1) * width]
    return [dict(row, **{field: row[field] - offset}) for row in rows]


def verify_starts(tables, order, batches):
    require(len(tables["starts"]) == len(order), "trial count")
    sizes = {key: batches * n for key, n in SIZES.items()}
    for key, count in sizes.items():
        require(len(tables[key]) == len(order) * count, key + " count")
    previous = 0
    pins, results, lines = {}, [], []
    for i, (name, work) in enumerate(order):
        start = tables["starts"][i]
        require((start["start"], start["server"], start["work"]) == (i, name, work), "trial order")
        require(previous < start["begin_ns"] < start["end_ns"], "process overlap")
        previous = start["end_ns"]
        pin = start["sha256"]
        require(len(bytes.fromhex(pin)) == 32 and pins.setdefault(name, pin) == pin, "binary")
        trial = {}
        for key, count in sizes.items():
            group = tables[key][i * count:(i + 1) * count]
            index = "trial" if key in ("windows", "bodies") else "start"
            require(all(r[index] == i for r in group), "trial identity")
            trial[key] = group
        windows, gets, waves = trial["windows"], trial["gets"], trial["waves"]
        # Each invocation checks exactly three periods. Keep absolute
        # timestamps and verify sequence numbers across the batch boundary.
        for batch in range(batches):
            lines.extend(boundaries(start, section(trial, batch, "windows", "turn", batch * 9),
                                    section(trial, batch, "bodies", "turn", batch * 9),
                                    section(trial, batch, "gets", "period", batch * 3)))
        for turn, (w, window) in enumerate(zip(waves, windows, strict=True)):
            require(w["work"] == work, "framing")
            elapsed = max(g["complete"] for g in gets[turn * 20:(turn + 1) * 20]) - window["trigger"]
            require(elapsed <= w["batch_ns"] - w["initial_ns"], "outside credit probes")
        samples = trial["periods"]
        misses, growth, peak, excess = period_metrics(name, samples, waves, gets)
        require((start["peak"], start["over_plan"]) == (peak, int(excess)), "peak")
        require(start["misses"] == misses, "mismatched limits or unaccounted shutdown failure")
        active = sum(r["active_ns"] for r in samples)
        cpu = sum(r["server_cpu_ns"] for r in samples)
        require(cpu <= 1000 * (start["process_cpu_us"] + 1), "process cpu")
        period_bounds(start, samples, windows)
        threads = max(r["threads"] for r in samples) - samples[0]["threads"]
        replies = sum(r["served"] for r in samples)
        results.append(dict(**start, growth=growth, quiet=samples[-1]["quiet_kib"],
                            thread_miss=threads > run.POOL_THREADS[name],
                            cpu_us=cpu / (1000 * replies), rate=replies * 1e9 / active,
                            p99=max(s["p99_ms"] for s in samples),
                            timed=[(g["complete"] - g["entered"]) / 1e6 for g in gets],
                            total=[(g["complete"] - windows[j // 20]["trigger"]) / 1e6
                                   for j, g in enumerate(gets)]))
    require(len(set(pins.values())) == len(pins), "same executable")
    return results, lines


def verify(tables, status):
    order = list(schedule())
    require(len(order) == 18, "schedule")
    results, lines = verify_starts(tables, order, batches=1)
    failed = any(r["misses"] or r["over_plan"] for r in results)
    require(status == f"{int(failed)}\n", "capture status")
    return results, lines


def lean(lines):
    check = subprocess.run(["lean", "--run", str(HERE / "Held.lean"), str(len(lines))],
                           input="\n".join(lines) + "\n", text=True, capture_output=True)
    require(check.returncode == 0 and check.stdout == f"{len(lines)} waves\n",
            check.stdout + check.stderr or "Lean replay failed")


def summarize(results):
    for work in ("fixed", "chunks"):
        for name in SERVERS:
            group = [r for r in results if r["work"] == work and r["server"] == name]
            print(name, work, "medians",
                  {k: round(median(r[k] for r in group), 3)
                   for k in ("cpu_us", "rate", "quiet", "peak", "p99")},
                  {k: round(median(t for r in group for t in r[k]), 3) for k in ("timed", "total")},
                  "growth", sum(r["growth"] for r in group), "peak", sum(r["over_plan"] for r in group),
                  "threads", sum(r["thread_miss"] for r in group))
    print("slowest write / trigger to verified ms",
          *(max(t for r in results for t in r[k]) for k in ("timed", "total")))


def load(folder):
    return {key: list(read(folder, key + ".csv")) for key in FILES}, (folder / "status").read_text()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", nargs="?", type=Path, default=HERE / "runs")
    parser.add_argument("--lean", action="store_true", help="check the waves and a premature resume")
    args = parser.parse_args()
    results, lines = verify(*load(args.folder))
    if args.lean:
        lean(lines)
        # Move the first writer's resume just before the last GET completes.
        # All intervals must still be positive. Only coverage should fail.
        stamps = list(map(int, lines[0].split()))
        stamps[1] = max(stamps[13::2]) - 1
        require(stamps[1] > stamps[0], "invalid negative control")
        try:
            lean([" ".join(map(str, stamps))])
        except ValueError as error:
            require("invalid count or coverage in wave 1" in str(error), "unexpected Lean error")
        else:
            raise ValueError("Lean accepted premature resume")
        print("Lean checked", len(lines), "waves and rejected premature resume")
    summarize(results)
