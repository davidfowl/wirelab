"""Replay the stop traces and summarize the same two generations in every process."""
import argparse
import json
from pathlib import Path

from .capture import ORDER, stop

ARCHIVE = Path(__file__).with_name("trials.jsonl")


def validate(run):
    stop.judge_mixed_stop([dict(row, builds=run["builds"]) for row in run["rows"]])
    samples = run["samples"]
    actions = ["sample"] * stop.CYCLES + (["collect", "trim"] if run["probe"] else [])
    for sample, action in zip(samples, actions, strict=True):
        parts = sample["parts"]
        if min(parts.values()) < 0 or abs(sum(parts.values()) - sample["pss"]) > 128:
            raise ValueError("mapping and rollup PSS disagree")
        counters = sample["counters"]
        if not run["probe"]:
            stop.equal(counters, None, "unexpected probe")
            continue
        stop.equal(counters["action"], action, "probe command")
        stop.equal((counters["serverGC"], counters["processors"]), (1, 4), "GC configuration")
        stop.equal(counters["arena"], counters["uordblks"] + counters["fordblks"], "allocator totals")
    heap = run["heap"]
    if run["probe"]:
        natural, collected, trimmed = [s["counters"] for s in samples[-3:]]
        if collected["gen2"] < natural["gen2"] + 2 or trimmed["gen2"] != collected["gen2"]:
            raise ValueError("expected two full collections before trim")
        stop.equal(heap["serverGC"], True, "server GC in dump")
        stop.equal(sum(heap["parts"].values()), sum(samples[-1]["parts"].values()), "dump partition")
    else:
        stop.equal(heap, None, "unexpected heap dump")


def report(path):
    runs = list(map(json.loads, path.read_text().splitlines()))
    for run, arm in zip(runs, ORDER + ORDER[::-1], strict=True):
        stop.equal((run["cache"], run["probe"]), arm, "launch order")
        stop.equal(run["builds"], runs[0]["builds"], "same binaries")
        validate(run)

    print("KiB except stop CPU in ms. Deltas are stop 13 minus stop 12.")
    print("cache probe  dPSS dArena dUsed dFree dManaged PSS16 GC Trim CPU13 CPU1-16 WireBytes")
    for run in runs:
        samples, rows = run["samples"], run["rows"]
        a, b = samples[11:13]
        cpu = sum(row["cpu_ns"] for row in rows[:-1])
        deltas, interventions, wire = ["-"] * 3, ["-"] * 2, "-"
        if run["probe"]:
            deltas = [round((b["counters"][k] - a["counters"][k]) / 1024)
                      for k in ("uordblks", "fordblks", "used")]
            interventions = [s["pss"] for s in samples[-2:]]
            wire = run["heap"]["buffers"]["wire"]["bytes"]
        print(run["cache"], run["probe"], b["pss"] - a["pss"],
              b["parts"].get("arenaShape", 0) - a["parts"].get("arenaShape", 0),
              *deltas, samples[15]["pss"], *interventions, round(rows[12]["cpu_ns"] / 1e6),
              round(cpu / 1e6), wire)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path, nargs="?", default=ARCHIVE)
    report(parser.parse_args().path)
