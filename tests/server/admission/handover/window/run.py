"""Keep every launch. Return failure if any workload missed its target."""
import argparse
import asyncio
from contextlib import nullcontext
from hashlib import sha256
import json
import os
from pathlib import Path
from tempfile import TemporaryFile
from time import monotonic_ns, process_time_ns

from bench.library import memory, process_clock
from tests.library import idle_slots
from tests.server.shutdown.competition import competition
from .. import check
from ..clock.capture import join
from ..clock.control import DELAY_NS
from ..run import drive, listener, percentile
from . import waiter
from .build import KINDS, POLICIES

# Compare the same executable on every workload. The failed long rule
# remains a control on both sides of the reuse / admission tradeoff.
CASES = ("waiter", "reuse", "crowded", "paired", "busy", "split", "idle", "silent", "started", "full")
LOADS = ("shared", "competing", "apart")


def schedule(cases, blocks, compete=False):
    for block in range(blocks):
        for case in cases:
            policies = POLICIES if case in ("waiter", "reuse") else POLICIES[:2]
            loads = {"crowded": LOADS[:2], "busy": ("shared", "apart"),
                     "split": ("shared", "apart")}.get(case, ("shared",))
            if compete:
                loads = ("competing",)
            kinds = KINDS if case in ("waiter", "reuse", "busy", "split", "crowded") else ("plain",)
            entries = [(case, load, kind, policy)
                       for load in loads for kind in kinds for policy in policies]
            for point in entries if block % 2 == 0 else reversed(entries):
                yield (block, *point)


def workload(case, port, log, row, *, move_delay_ms=0, reuse_ns=DELAY_NS):
    if case == "waiter":
        waiter.exercise(port, log, row, move_delay_ms=move_delay_ms)
    elif case == "reuse":
        from . import reuse
        reuse.exercise(port, log, row, delay_ns=reuse_ns)
    elif case in ("busy", "split"):
        from . import busy
        busy.exercise(port, log, row, case == "split")
    elif case in ("idle", "silent"):
        row["waiter_ms"] = idle_slots.idle(port, 8, case == "silent") * 1000
    elif case == "started":
        seconds, age = idle_slots.started(port, 8, 0)
        row.update(waiter_ms=seconds * 1000, idle_ms=age)
    else:
        options = {
            "spare": (6, 10, .05, 1, 1), "fixed": (16, 10, .05, 1, 1),
            "crowded": (16, 3, .05, 1, 1), "paired": (16, 1.5, .05, 3, 2),
            "full": (8, 1.5, 0, 2, 1),
        }
        clients = [] if log is not None else None
        limit = 40 if case in ("fixed", "spare") else None
        tally = asyncio.run(drive(port, *options[case], trace=clients, limit=limit))
        row.update({k: tally[k] for k in ("cut", "lost", "lost_new", "noticed", "announced")})
        row.update(batches=sum(tally["done"]), least=min(tally["done"]),
                   shortest_ms=min(tally["served"], default=None),
                   admission_p99_ms=percentile(tally["admission"], .99),
                   reply_p99_ms=percentile(tally["reply"], .99))
        if log is not None:
            # Never change the child's shared file offset.
            lines = os.pread(log.fileno(), os.fstat(log.fileno()).st_size, 0).decode().splitlines()
            row.update(join(lines, clients))
        if limit is not None:
            row["last_announced"] = tally["last_announced"]
            row["reconnects"] = tally["reconnects"]
            if row["least"] != limit or row["batches"] != limit * options[case][0]:
                raise ValueError("incomplete fixed workload")
        if case == "spare":
            if any(row[key] for key in ("lost", "lost_new", "noticed", "announced")):
                raise ValueError("unexpected close below capacity")
            return
        if error := check.violation("crowded" if case == "fixed" else case, row):
            raise ValueError(error)


def launch(binary, point, cpus, *, arguments=(), output=None, move_delay_ms=0, reuse_ns=DELAY_NS):
    block, case, load, kind, policy = point
    row = dict(block=block, case=case, load=load, kind=kind, policy=policy, passed=False)
    client, server = cpus[0], cpus[int(load == "apart")]
    try:
        with competition(load == "competing"), (TemporaryFile() if kind == "probe" else nullcontext()) as log:
            os.sched_setaffinity(0, {server})
            target = log if log is not None else output
            with listener(str(binary), arguments=arguments, **({"output": target} if target is not None else {})) as (process, port):
                os.sched_setaffinity(0, {client})
                pid = process.pid
                clock = process_clock(pid)
                row["before_kib"] = memory(pid, "smaps_rollup", "Rss")
                start, host, cpu = monotonic_ns(), process_time_ns(), clock()
                try:
                    workload(case, port, log, row, move_delay_ms=move_delay_ms, reuse_ns=reuse_ns)
                finally:
                    row.update(server_ns=clock() - cpu, client_ns=process_time_ns() - host,
                               elapsed_ns=monotonic_ns() - start,
                               after_kib=memory(pid, "smaps_rollup", "Rss"),
                               peak_kib=memory(pid, "status", "VmHWM"))
        if case in ("fixed", "spare") and row["elapsed_ns"] >= 10_000_000_000:
            raise ValueError("fixed workload exceeded ten seconds")
        row["passed"] = True
    except (AssertionError, KeyError, OSError, ValueError, RuntimeError) as error:
        row["error"] = str(error) or type(error).__name__
    finally:
        os.sched_setaffinity(0, {client})
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("--cases", nargs="+", choices=CASES, default=CASES)
    parser.add_argument("--blocks", type=int, default=2)
    parser.add_argument("--compete", action="store_true", help="add one competing job to the controlled cases")
    args = parser.parse_args()
    if args.compete and not set(args.cases) <= {"waiter", "reuse"}:
        parser.error("use --compete with --cases waiter reuse")
    if not __debug__ or args.blocks < 1 or len(set(args.cases)) != len(args.cases):
        parser.error("enable assertions and use positive blocks and distinct workloads")
    cpus = sorted(os.sched_getaffinity(0))[:2]
    if len(cpus) < 2:
        parser.error("need two CPUs")
    apps = {f"{p}/{k}": args.work.resolve() / p / k / "examples/blood/probe" for p in POLICIES for k in KINDS}
    hashes = {key: sha256(file.read_bytes()).hexdigest() for key, file in apps.items()}
    info = dict(cpus=cpus, builds=hashes, blocks=args.blocks, cases=args.cases)
    if args.compete:
        info["compete"] = True
    print(json.dumps(info), flush=True)
    os.sched_setaffinity(0, {cpus[0]})
    failed = False
    for point in schedule(args.cases, args.blocks, args.compete):
        row = launch(apps[f"{point[-1]}/{point[-2]}"], point, cpus)
        print(json.dumps(row, separators=(",", ":")), flush=True)
        failed |= not row["passed"]
    raise SystemExit(int(failed))


if __name__ == "__main__":
    main()
