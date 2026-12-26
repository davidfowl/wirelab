"""Run the #198 four-client schedule with separate arrival and completion times."""
import argparse
import json
from math import ceil
import multiprocessing
import os
from pathlib import Path
import platform
import select
import socket
import tempfile
import time

from bench.paired import run as paired
from ..repeat import client, schedule
from ..run import build_probes, digest, prepare, run
from .receive import clocks, collect, Receiver, split, STAMP, TimedPool

LANES = 4
WORK = (LANES, "C#", 3, 32, 64)


def control():
    # A byte is already readable before sleeping. Hold the reader, then hold
    # completion separately. EOF must leave the last data timestamp intact.
    with socket.create_server(("127.0.0.1", 0)) as listener, \
            socket.create_connection(listener.getsockname(), paired.TIMEOUT) as peer, \
            listener.accept()[0] as sender:
        peer.setsockopt(socket.SOL_SOCKET, STAMP, 1)
        reader = Receiver(peer)
        delay = 10_000_000
        start = time.perf_counter_ns()
        sent = clocks()
        sender.sendall(b"abc")
        sender.shutdown(socket.SHUT_WR)
        if not select.select([peer], [], [], paired.TIMEOUT)[0]:
            raise TimeoutError("control data missing")
        time.sleep(delay / 1e9)
        if reader.read(3) != b"abc" or reader.read(1):
            raise ValueError("control data changed")
        time.sleep(delay / 1e9)
        result = split(start, sent, reader.last, time.perf_counter_ns())
        if min(result[3:]) < delay:
            raise ValueError("client delay assigned to wrong phase")
        return dict(delay_ns=delay, sample=result)


def details(batches, metrics):
    samples = [s for batch in batches for s in batch]
    if len(batches) != LANES or any(len(b) != 1024 for b in batches):
        raise ValueError("missing lane data")

    def ranks(values):
        values = sorted(values)
        return [values[ceil(len(values) * p) - 1] for p in (.50, .99)]

    if ranks(s[0] for s in samples) != [metrics["p50_ns"], metrics["p99_ns"]]:
        raise ValueError("lane data disagrees with timed sample")
    phases = {key: ranks(s[i] for s in samples)
              for i, key in enumerate(("pre", "wire", "late", "post"), 1)}
    phases["middle"] = ranks(s[0] for i, s in enumerate(samples) if i % 64 not in (0, 63))
    slow = sorted(enumerate(samples), key=lambda item: -item[1][0])[:41]
    return dict(phases=phases, tail=[[i, *s] for i, s in slow])


def capture(folder, cpus):
    if not __debug__ or (platform.system(), platform.machine()) != ("Linux", "x86_64"):
        raise RuntimeError("requires Linux x86-64 and enabled wire assertions")
    if len(set(cpus)) != 4 or not set(cpus) <= os.sched_getaffinity(0):
        raise ValueError("choose four different available CPUs")
    clients, servers = cpus[:2], cpus[2:]
    folder.mkdir()
    metadata = dict(kernel=platform.release(), python=platform.python_version(),
                    processors=os.environ.get("DOTNET_PROCESSOR_COUNT"), control=control())
    (folder / "control.json").write_text(json.dumps(metadata, indent=2) + "\n")
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        apps = prepare(work)
        inline = {k: dict(driver=digest(app / run.DRIVER), library=digest(app / "Http11.dll"))
                  for k, app in apps.items()}
        (folder / "builds.json").write_text(json.dumps(inline, indent=2) + "\n")
        build_probes(work, apps, folder)
        os.sched_setaffinity(0, servers)
        ctx = multiprocessing.get_context("spawn")
        with ctx.Pool(LANES, client, (ctx.Barrier(LANES), clients)) as pool, \
                (folder / "4.jsonl").open("x") as log, (folder / "ordinary.jsonl").open("x") as base:
            for trial, comparison, arms in schedule():
                # Use the same stock binary to quantify observer cost in both
                # orders without inserting an extra process inside a pair.
                def ordinary():
                    metrics = paired.measure(pool, *WORK, work / "before/Paired.dll")
                    print(json.dumps(dict(trial=trial, **metrics)), file=base, flush=True)

                if comparison == "aa" and trial % 2:
                    ordinary()
                for arm in arms:
                    metrics = paired.measure(TimedPool(pool), *WORK, work / arm / "Paired.dll")
                    batches = pool.map(collect, range(LANES), chunksize=1)
                    row = dict(trial=trial, comparison=comparison, arm=arm, lanes=LANES,
                               client=clients, server=servers, **metrics, **details(batches, metrics))
                    print(json.dumps(row), file=log, flush=True)
                if comparison == "aa" and not trial % 2:
                    ordinary()
                print(trial, comparison, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--cpus", type=int, nargs=4, required=True, metavar=("C1", "C2", "S1", "S2"))
    args = parser.parse_args()
    capture(args.folder, args.cpus)
