"""Replay worker decisions and client intervals, keeping the progress gate separate."""
import argparse
import json
from pathlib import Path
import re
from statistics import median
import subprocess
import tempfile

from tests.server.admission.receipt_order import report as receipt
from tests.server.admission.resume_delay.report import classify, LIMIT
from . import report
from .run import schedule

HERE = Path(__file__).resolve().parent


def compact(root):
    settings = json.loads((root / "builds.json").read_text())
    yield settings
    for name, case, arm in schedule():
        yield report.record(root / name, settings, name, case, arm)


def prove(samples):
    # Sharp placement bounds are conditional on exact accounting. Keep
    # observations outside that model visible and check infeasibility.
    lines = [(HERE / "Queue.lean").read_text()]
    for pre, post, wait in sorted(set(samples)):
        if wait > pre + post:
            goal = f"Queue.feasible {pre} {post} {wait} = false"
        else:
            goal = (f"Queue.feasible {pre} {post} {wait} = true ∧ "
                    f"Queue.bounds {pre} {post} {wait} = ({max(0, wait-post)}, {min(pre, wait)})")
        lines.append(f"example : {goal} := by decide")
    with tempfile.TemporaryDirectory() as folder:
        proof = Path(folder) / "Replay.lean"
        proof.write_text("\n".join(lines) + "\n")
        subprocess.run(["lean", "-DwarningAsError=true", proof], check=True, timeout=120)


def describe(case, arm, rows):
    print(case, arm, {k: sum(r[k] for r in rows) for k in (
        "replies", "failed", "unattempted", "included", "pauses_at_least_100ms", "throttles")})
    print("Median launch client CPU, server CPU, waiter, p99 reply (ms)",
          median(r["client_cpu_ns"] for r in rows) / 1e6,
          median(r["server"]["cpu_ns"] for r in rows) / 1e6,
          median(r["waiter_ms"] for r in rows), median(r["reply_ms"]["99"] for r in rows))
    crossings, cuts = [], []
    for row in rows:
        failed = {(m["index"], m["number"]): m for m in row["misses"]}
        for k, (i, j, sample, _, _) in enumerate(row["retained"]):
            start, _, _, _, lo, hi, cpu, _ = sample
            wait = None
            if arm == "queue":
                before, after = row["waits"][k]
                wait = after - before
            if (i, j) in failed:
                miss = failed[i, j]
                print("Loss", row["name"], i, j, miss["order"], "wall, CPU, wait ns", hi-lo, cpu, wait)
                if wait is not None and "worker" in miss:
                    # Selection happens somewhere between these two log samples.
                    # Clip both ends to the client bracket, which can finish first.
                    worker = miss["worker"]
                    early = min(hi, max(lo, worker["candidate"]))
                    late = min(hi, max(lo, worker["decision_ns"]))
                    cuts.extend([(t-lo, hi-t, wait) for t in (early, late)])
                    if wait <= hi-lo:
                        print("Conditional pre-selection wait ns", max(0, wait-(hi-early)), min(wait, late-lo))
                    else:
                        print("Wait exceeds bracket, no placement bound")
            if classify(sample, "restore") == "during":
                target = start + LIMIT
                crossings.append((target - lo, hi - target, cpu, wait))
    print("Crossings", len(crossings))
    if crossings:
        print("Median bracket wall and CPU ns", median(a+b for a, b, _, _ in crossings),
              median(c for _, _, c, _ in crossings))
    if arm != "queue":
        return []
    if crossings:
        print("Median runnable wait ns", median(w for _, _, _, w in crossings))
        print("Wait at least half the bracket", sum(2*w >= a+b for a, b, _, w in crossings))
        print("Wait exceeds wall", sum(w > a+b for a, b, _, w in crossings))
        print("CPU plus wait exceeds wall", sum(c+w > a+b for a, b, c, w in crossings))
        print("Positive lower bound", sum(b < w <= a+b for a, b, _, w in crossings))
    return cuts + [(a, b, w) for a, b, _, w in crossings]


def replay(records):
    settings, *rows = records
    files = {"Example.dll", "Http11.dll", "Meter.dll", "restore.so", "runqueue.so", "idle_slots.py"}
    if (settings["client"] == settings["other"] or set(settings["builds"]) != files or
            any(not re.fullmatch("[0-9a-f]{64}", h) for h in settings["builds"].values())):
        raise ValueError("wrong build identities or CPUs")
    claims, failed, groups = [], [], {}
    for (name, case, arm), row in zip(schedule(), rows, strict=True):
        claims.extend(report.check(row, name, arm))
        groups.setdefault((case, arm), []).append(row)
        if row["failed"] or "inconclusive" in row:
            failed.append(name)
    receipt.prove(claims)
    samples = []
    for (case, arm), group in groups.items():
        samples.extend(describe(case, arm, group))
    prove(samples)
    print("Verified launch records", len(rows), "placement checks", len(samples))
    if failed:
        raise SystemExit("Progress failed or incomplete in " + ", ".join(failed))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--raw", type=Path)
    source.add_argument("--saved", type=Path, default=HERE / "results.jsonl")
    parser.add_argument("--save", type=Path)
    args = parser.parse_args()
    if not __debug__ or (args.save and not args.raw):
        parser.error("enable assertions and save only from a raw capture")
    if args.raw:
        records = list(compact(args.raw))
        if args.save:
            with args.save.open("x") as out:
                for record in records:
                    print(json.dumps(record, separators=(",", ":")), file=out)
    else:
        records = [json.loads(line) for line in args.saved.read_text().splitlines()]
    replay(records)
