"""Observe callback entry and resumption on the same 8+1 peer schedule."""
import argparse
import csv
from pathlib import Path
import shutil
import sys

from bench.csharp import dispatch
from conformance.run import equal
from ..dispatch import PEERS, WINDOW_MS
from ..run import setting
from .pressure.run import measure, PAYLOAD

BUILDS = {"default": "stock", "inline": "stock", "entry": "entry", "early": "early", "reuse": "reuse"}


def schedule():
    for label in BUILDS:
        for phase in ("handler", "producer", "resumed"):
            for wait in ("async", "sync"):
                yield label, phase, wait


def validate(rows):
    for row, key in zip(rows, schedule(), strict=True):
        label, phase, wait = key
        equal((row["build"], row["phase"], row["wait"]), key, "callback")
        equal(int(row["window_ms"]), WINDOW_MS, "observation window")
        equal(int(row["probes"]), PEERS, "independent peers")
        equal(int(row["bytes_before_pause"]), {"handler": 0, "producer": 1, "resumed": len(PAYLOAD)}[phase],
              "bytes delivered before pause observation")
        loop = label == "inline" or (label == "entry" and phase == "resumed")
        equal(int(row["pool"]), int(not loop), f"{key} pool")
        expected = 0 if loop and wait == "sync" else PEERS
        equal(int(row["complete"]), expected, f"{key} completed")
        equal(int(row["pending"]), PEERS - expected, f"{key} pending")


def run(work):
    for tree in set(BUILDS.values()):
        for name in ("Pressure.dll", "Pressure.deps.json", "Pressure.runtimeconfig.json"):
            shutil.copy(work / "pressure" / name, work / tree / "publish")
    rows = []
    for label, phase, wait in schedule():
        folder = work / BUILDS[label] / "publish"
        runtime = "default" if label == "default" else "inline"
        if phase == "resumed":
            result = measure(folder / "Pressure.dll", runtime, wait)
        else:
            with setting(runtime):
                result = dispatch.measure(folder / "Checks.dll", "default", phase, wait, PEERS, WINDOW_MS)
            result["bytes_before_pause"] = int(phase == "producer")
        row = dict(build=label, phase=phase, wait=wait)
        for field in ("bytes_before_pause", "thread", "pool", "probes", "window_ms",
                      "complete", "pending", "observed_ms", "recovery_ms"):
            row[field] = result[field]
        if not rows:
            writer = csv.DictWriter(sys.stdout, row, lineterminator="\n")
            writer.writeheader()
        writer.writerow(row)
        sys.stdout.flush()
        rows.append(row)
    validate(rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", nargs="?", type=Path)
    args = parser.parse_args()
    if args.work:
        run(args.work.resolve())
    else:
        with Path(__file__).with_suffix(".csv").open() as samples:
            validate(csv.DictReader(samples))
        print("All 30 observed callback states match, including the blocking controls.")
