"""Observe quiet memory after repeated mixed upload waves on one archived C# process."""
import asyncio
from functools import partial
from pathlib import Path
from time import monotonic_ns, sleep

from bench.library import memory
from bench.soak import paced, run
from bench.soak.origin import demand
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


def measure(pid, origin, port, record, *, observe_tail=False):
    record["waves"] = []
    for index in range(demand.PERIODS):
        row = dict(samples=[], queries=0, finished=0, refusal=[])
        record["waves"].append(row)
        task = check.wave(pid, origin, port, row, offset=2 * index)
        asyncio.run(asyncio.wait_for(task, paced.EXCHANGE_TIMEOUT))
        start = monotonic_ns()
        sleep(QUIET_SECONDS)
        row.update(idle_ns=monotonic_ns() - start, **run.holding(pid),
                   quiet_kib=memory(pid, "status", "VmRSS"), hwm_kib=memory(pid, "status", "VmHWM"))
        if observe_tail:
            row["pool_workers"] = workers(pid)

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


def validate(record):
    rows = record["waves"]
    if len(rows) != demand.PERIODS:
        raise ValueError("missing wave")
    check.validate_run(record, rows)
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
    args = parser.parse_args()
    check.main(args, partial(measure, observe_tail=args.observe_tail), validate)
