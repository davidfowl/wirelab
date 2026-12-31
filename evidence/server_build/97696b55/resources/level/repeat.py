"""Observe quiet memory after repeated mixed upload waves on one archived C# process."""
import asyncio
from functools import partial
from pathlib import Path
from time import monotonic_ns, sleep

from bench.library import memory
from bench.soak import paced, run
from bench.soak.origin import demand, sockets
from bench.soak.origin.replay import SECOND
from .. import check

# Match the minimum quiet interval in run.quiet without polling or forcing a GC.
QUIET_SECONDS = 2


def workers(pid):
    # Keep a separate count. Threads can disappear during the directory walk.
    count = 0
    for task in Path(f"/proc/{pid}/task").iterdir():
        try:
            count += (task / "comm").read_bytes().rstrip() == b".NET TP Worker"
        except FileNotFoundError:
            continue
    return count


def quiet(pid, origin):
    # Count and identify descriptors together. A mismatch stays in the record.
    identities = {}
    state = sockets.snapshot(pid, origin, socket_fds=identities)
    process = Path("/proc") / str(pid)
    threads = int((process / "status").read_text().split("Threads:")[1].split()[0])
    return dict(sockets=state["sockets"], socket_fds=identities, threads=threads,
                fds=len(list((process / "fd").iterdir())))


def measure(pid, origin, port, record, *, observe_tail=False, cadence_seconds=None):
    record["waves"] = []
    if cadence_seconds:
        record["cadence_seconds"] = cadence_seconds
        first = monotonic_ns()
    for index in range(demand.PERIODS):
        row = dict(samples=[], queries=0, finished=0, refusal=[])
        record["waves"].append(row)
        if cadence_seconds:
            due = first + index * cadence_seconds * SECOND
            row.update(due_ns=due, started_ns=monotonic_ns())
        task = check.wave(pid, origin, port, row, offset=2 * index)
        asyncio.run(asyncio.wait_for(task, paced.EXCHANGE_TIMEOUT))
        start = monotonic_ns()
        if cadence_seconds:
            row["idle_started_ns"] = start
            sleep(max(QUIET_SECONDS, (due + cadence_seconds * SECOND - start) / SECOND))
        else:
            sleep(QUIET_SECONDS)
        row.update(idle_ns=monotonic_ns() - start, **quiet(pid, origin),
                   quiet_kib=memory(pid, "status", "VmRSS"), hwm_kib=memory(pid, "status", "VmHWM"))
        if observe_tail:
            row["pool_workers"] = workers(pid)
        if "limits" in record:
            check.observe(pid, record)

    if observe_tail:
        # Keep this separate from the release checks. Never substitute these
        # samples for the ones taken between waves, even if all workers retire.
        record["tail"] = []
        start = monotonic_ns()
        for _ in range(demand.SECONDS * run.POOL_PERIODS["C#"]):
            sleep(1)
            record["tail"].append(dict(elapsed_ns=monotonic_ns() - start, **run.holding(pid),
                                       pool_workers=workers(pid), rss_kib=memory(pid, "status", "VmRSS"),
                                       hwm_kib=memory(pid, "status", "VmHWM")))


def validate_cadence(record, rows, isolated):
    if record.get("cadence_seconds") != demand.SECONDS:
        raise ValueError("expected 30-second cadence")
    first = demand.count(rows[0], "due_ns")
    if isolated and record["queues"]["samples"][0]["ended_ns"] > first:
        raise ValueError("late queue baseline")
    for i, row in enumerate(rows):
        due = first + i * demand.SECONDS * SECOND
        start = demand.count(row, "started_ns")
        idle = demand.count(row, "idle_started_ns")
        end = idle + demand.count(row, "idle_ns")
        if (demand.count(row, "due_ns") != due or not due <= start <= due + demand.TAIL_NS
                or idle < start + row["recovery_ns"] or end < due + demand.SECONDS * SECOND
                or (i + 1 < len(rows) and end > rows[i + 1]["started_ns"])):
            raise ValueError("wave cadence")
        if isolated:
            readings = record["limits"]
            if readings[i]["ended_ns"] > start or end > readings[i + 1]["began_ns"]:
                raise ValueError("misplaced wave reading")
            check.validate_fds(row, rows[0]["samples"][0]["listener"])


def validate(record, *, isolated=False):
    rows = record["waves"]
    if len(rows) != demand.PERIODS:
        raise ValueError("missing wave")
    isolated = isolated or "limits" in record or "origin_identity" in record
    check.validate_run(record, rows, isolated=isolated)
    if isolated or "cadence_seconds" in record:
        validate_cadence(record, rows, isolated)
    baseline = rows[0]["samples"][0]["sockets"]
    for i, row in enumerate(rows):
        if row["idle_ns"] < QUIET_SECONDS * SECOND or row["sockets"] != baseline:
            raise ValueError("quiet interval or sockets")
        if not 0 < row["quiet_kib"] <= row["hwm_kib"] <= run.PLAN_KIB["C#"](0):
            raise ValueError("quiet memory or process peak")
        if row["threads"] < 1 or run.staying("C#", rows[:i + 1], rows[0]["threads"]):
            raise ValueError("quiet threads")
    half = len(rows) // 2
    before, after = (max(row["quiet_kib"] for row in part) for part in (rows[:half], rows[half:]))
    if after > before * run.GROWTH:
        raise ValueError("quiet RSS growth")


if __name__ == "__main__":
    parser = check.arguments(__doc__)
    parser.add_argument("--observe-tail", action="store_true", help="sample worker counts after traffic stops")
    parser.add_argument("--cadence-seconds", type=int, choices=[demand.SECONDS],
                        help="schedule each wave on a fixed 30-second boundary")
    args = parser.parse_args()
    if args.origin_group and not args.cadence_seconds:
        parser.error("--origin-group requires --cadence-seconds 30")
    check.main(args, partial(measure, observe_tail=args.observe_tail, cadence_seconds=args.cadence_seconds),
               partial(validate, isolated=bool(args.origin_group)))
