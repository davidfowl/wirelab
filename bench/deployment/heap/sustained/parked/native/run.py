"""Native AOT store comparison with all six launch orders and a duplicate control."""
import argparse
import json
from pathlib import Path
import time
from unittest.mock import patch

from bench.deployment.run import SIZE, digest, launch, snapshot
from bench.deployment.heap.idle import quiet
from bench.deployment.heap.sustained.run import COHORTS, WAVES, replace, watcher
from bench.deployment.heap.check import suffix
from bench.scale.active import run as active
from comparison.boundary import run as boundary
from .build import ARMS, verify

NAMES = ("stock", "split", "repeat")


def orders():
    for names in (NAMES, NAMES[::-1]):
        for i in range(len(names)):
            yield names[i:] + names[:i]


def identities(work):
    results = {}
    client = digest(work / "active")
    for name in ARMS:
        root = work / name
        store = root / "native/Store"
        results[name] = dict(app=digest(store), library=digest(root / "Http11.dll"),
                             build_id=verify(store, name == "split"), client=client)
    if any(results["stock"][k] == results["split"][k] for k in ("app", "library", "build_id")):
        raise ValueError("expected two separate native stores")
    results["repeat"] = results["stock"]
    return results


def executable(proc, expected):
    if digest(Path(f"/proc/{proc.pid}/exe")) != expected:
        raise RuntimeError("unexpected executable")


def checks(work, ids):
    histories = boundary.histories()
    for name in ARMS:
        with launch(work / name, "aot") as (proc, port, _):
            executable(proc, ids[name]["app"])
            suffix(port)
            for check in (boundary.check_pipeline, boundary.check_replacement, boundary.check_bodyless,
                          boundary.check_lengths, boundary.check_empty_trailers, boundary.check_links):
                check("C#", port)
            for history in histories:
                boundary.check_history(port, history)
        print(name, len(histories), "histories passed", flush=True)


def measure(work, ids, idle):
    with (work / ("idle.jsonl" if idle else "trials.jsonl")).open("x") as stream:
        for number, order in enumerate(orders(), 1):
            for name in order:
                root = work / ("stock" if name == "repeat" else name)
                print("idle" if idle else "active", number, name, flush=True)

                def record(sample):
                    sample.update(round=number, server=name, **ids[name])
                    print(json.dumps(sample, separators=(",", ":")), file=stream, flush=True)

                if idle:
                    record(quiet(root, "aot"))
                    continue
                with launch(root, "aot") as (proc, port, pids):
                    executable(proc, ids[name]["app"])
                    for cohort in range(1, COHORTS + 1):
                        with patch.object(active, "store", active.store if cohort == 1 else replace):
                            row = active.measure(proc, work / "active", port, SIZE, "C#")
                        if row["status"] != "ok" or not watcher(proc.pid):
                            raise RuntimeError(f"{name} {cohort} {row['status']}, expected Linux watcher")
                        time.sleep(1)
                        row.update(cohort=cohort, clients=SIZE, closed_kib=snapshot(proc, pids))
                        record(row)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("mode", choices=("check", "active", "idle"))
    args = parser.parse_args()
    if not __debug__:
        parser.error("response checks require assertions")
    root = args.work.resolve()
    before = identities(root)
    if args.mode == "check":
        checks(root, before)
    else:
        with patch.object(active, "WAVES", WAVES):
            measure(root, before, args.mode == "idle")
    if identities(root) != before:
        raise RuntimeError("build changed")
