"""Recheck the three-byte results on separate logical CPUs."""
import argparse
import json
import multiprocessing
import os
from pathlib import Path
import tempfile

from bench.paired import run as paired
from .run import HERE, prepare, build_probes, digest, verify_builds, run
from .sockets import summarize


def client(barrier, cpus):
    os.sched_setaffinity(0, cpus)
    paired.init_worker(barrier)


def schedule():
    # Cross pair order and process order. Both comparisons reuse one stock assembly.
    for n in range(8):
        for label in (("aa", "ab") if n % 2 == 0 else ("ab", "aa")):
            arms = ("before", "after" if label == "ab" else "control")
            yield n + 1, label, arms if n % 4 < 2 else arms[::-1]


def capture(folder, cpus):
    if not __debug__:
        raise RuntimeError("enable Python assertions for wire checks")
    if len(set(cpus)) != 4 or not set(cpus) <= os.sched_getaffinity(0):
        raise ValueError("choose four different available CPUs")
    clients, servers = cpus[:2], cpus[2:]
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        apps = prepare(work)
        inline = {k: dict(driver=digest(app / run.DRIVER), library=digest(app / "Http11.dll"))
                  for k, app in apps.items()}
        folder.mkdir()
        (folder / "builds.json").write_text(json.dumps(inline, indent=2) + "\n")
        build_probes(work, apps, folder)
        os.sched_setaffinity(0, servers)
        ctx = multiprocessing.get_context("spawn")
        for lanes in (1, 4):
            with ctx.Pool(lanes, client, (ctx.Barrier(lanes), clients)) as pool, (folder / f"{lanes}.jsonl").open("x") as log:
                for trial, comparison, arms in schedule():
                    for arm in arms:
                        metrics = paired.measure(pool, lanes, "C#", 3, 32, 64, work / arm / "Paired.dll")
                        row = dict(trial=trial, comparison=comparison, arm=arm, lanes=lanes, client=clients,
                                   server=servers, **metrics)
                        print(json.dumps(row), file=log, flush=True)
                    print(lanes, trial, comparison, flush=True)


def replay(folder):
    verify_builds(*(json.loads((folder / name).read_text()) for name in ("builds.json", "sockets.json")))
    masks = [replay_load(folder, lanes) for lanes in (1, 4)]
    if masks[0] != masks[1]:
        raise ValueError("CPU assignment changed across loads")


def replay_load(folder, lanes):
    rows = iter(map(json.loads, (folder / f"{lanes}.jsonl").read_text().splitlines()))
    groups = {"aa": [], "ab": []}
    cpus = set()
    for trial, comparison, arms in schedule():
        pair = []
        for arm in arms:
            row = next(rows, {})
            if (row.get("trial"), row.get("comparison"), row.get("arm")) != (trial, comparison, arm):
                raise ValueError("incomplete or reordered pair")
            if row["lanes"] != lanes or row["requests"] != 4096 or not 0 < row["p50_ns"] <= row["p99_ns"] <= row["wall_ns"]:
                raise ValueError("invalid workload or latency")
            if min(row[k] for k in ("cpu_ns", "allocated_bytes", "peak_kib")) <= 0:
                raise ValueError("invalid counter")
            client_mask, server_mask = row["client"], row["server"]
            if any(not isinstance(mask, list) or len(mask) != 2
                   or any(type(cpu) is not int or cpu < 0 for cpu in mask)
                   for mask in (client_mask, server_mask)):
                raise ValueError("invalid CPU assignment")
            cpus.add((*client_mask, *server_mask))
            pair.append(row)
        groups[comparison].append(pair if arms[0] == "before" else pair[::-1])
    if list(rows) or len(cpus) != 1 or len(set(next(iter(cpus)))) != 4:
        raise ValueError("unexpected data or CPU assignment")
    for k, pairs in groups.items():
        print(lanes, k, summarize(pairs, 4096))
    return cpus.pop()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, nargs="?", default=HERE / "repeat")
    parser.add_argument("--cpus", type=int, nargs=4, metavar=("C1", "C2", "S1", "S2"))
    args = parser.parse_args()
    if args.cpus:
        capture(args.folder, args.cpus)
    replay(args.folder)
