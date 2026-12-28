"""Stop the last group at different lengths. Force GC only after natural samples."""
import json
import os
from pathlib import Path
import sys
import time

from ..capture import ARMS, PEERS, WAVES, artifacts, base, cycle, pace, require, retained, run

LENGTHS = (2, 8, 16, 32)


def jobs():
    first = [(n, lanes, arm) for i, n in enumerate(LENGTHS)
             for lanes in ((4, PEERS) if i % 2 == 0 else (PEERS, 4)) for arm in ARMS[:2]]
    for batch, order in enumerate((first, reversed(first)), 1):
        for waves, lanes, arm in order:
            yield dict(batch=batch, waves=waves, lanes=lanes, arm=arm)


def measure(root, pins, arm, lanes, waves, batch):
    binary = root / f"{arm}-probe/app/Store"
    with base.port_lock(base.PORT), base.run.child([binary, str(base.PORT), "1024"]) as proc:
        base.run.ready(proc)
        config = run.budget.config(proc)
        ids = base.identity(proc.pid)
        digest = base.digest(Path(f"/proc/{proc.pid}/exe"))
        require(len(ids) == 1 and digest == pins[run.key(arm, True)], "probe identity")

        def sample(*, empty=False):
            peers = retained.drained(ids) if empty else base.connected(ids)
            return dict(peers=peers, pss=base.pss(ids), gc=base.run.counters(proc, "sample"))

        idle = sample(empty=True)
        base.store(base.PORT, run.PAYLOAD)
        groups = []
        for count in (WAVES, WAVES, waves):
            group = cycle(root, proc, ids, sample, lanes, False, True, waves=count)
            # The original archive covers latency. Keep only the workload and
            # memory observations here, after validating all driver clocks.
            groups.append({k: group[k] for k in ("warm", "checked", "end", "final_checked",
                                                 "before_close", "drained")})
        then = time.monotonic_ns()
        time.sleep(run.QUIET_NS / 1e9)
        quiet = time.monotonic_ns() - then
        empty = sample(empty=True)
        # No further traffic or natural memory samples in this process.
        gc = base.run.counters(proc, "collect")
        collected = dict(peers=retained.drained(ids), pss=base.pss(ids), gc=gc)
        require(proc.poll() is None and base.identity(proc.pid) == ids, "process changed")
    return dict(binary=digest, config=config, idle=idle, groups=groups, quiet_ns=quiet,
                empty=empty, collected=collected)


def capture(root):
    require(__debug__ and os.sched_getaffinity(0) == pace.SERVER
            and os.getenv("DOTNET_PROCESSOR_COUNT") == "4", "four server CPUs and assertions")
    require(not any(k.upper().startswith(("DOTNET_GC", "COMPLUS_", "MALLOC_", "LD_PRELOAD"))
                    for k in os.environ), "runtime overrides")
    pins = artifacts(root, True)
    with (root / "turnover.jsonl").open("x") as out:
        print(json.dumps(pins), file=out, flush=True)
        for job in jobs():
            print(job, flush=True)
            try:
                row = measure(root, pins, **job)
            except Exception as exc:
                print(json.dumps(dict(job, failed=type(exc).__name__)), file=out, flush=True)
                raise
            print(json.dumps(dict(job, **row), separators=(",", ":")), file=out, flush=True)
    require(artifacts(root, True) == pins, "changed probes")


if __name__ == "__main__":
    os.umask(0o077)
    capture(Path(sys.argv[1]).resolve())
