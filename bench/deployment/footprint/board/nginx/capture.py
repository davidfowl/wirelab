"""One paced client for a native task board and a two-worker file server."""
from contextlib import contextmanager
from functools import partial
import json
import os
from pathlib import Path
import resource
import sys
import time
from unittest.mock import patch

from .. import capture as board
from ..cpus.capture import ARMS, PEERS, SERVER, WAVES, base, native, pace, placement, quota, require, retained, run
from . import host

HERE = Path(__file__).parent
NGINX = "a5a41b9efc9be2d523c9a044966d0aefa6a9bc0df4981c00646036667e512140"


def artifacts(root):
    pins = board.artifacts(root)
    require(base.digest(root / "nginx") == NGINX, "different nginx binary")
    return dict(pins, nginx=NGINX)


def schedule():
    # Rotate, then reverse. Each board variant both follows and precedes
    # nginx once and runs twice in each position within the three boards.
    for index in range(3):
        order = ARMS[index:] + ARMS[:index]
        for arm in ("nginx", *order):
            yield 2 * index + 1, arm
        for arm in (*order[::-1], "nginx"):
            yield 2 * index + 2, arm


@contextmanager
def application(root, arm):
    if arm == "nginx":
        with host.host(root) as pair:
            yield pair
        return
    app = root / ("cached-ordinary" if arm == "cached" else "stock-ordinary") / "app/Apps"
    with base.port_lock(base.PORT), base.run.child([app, str(base.PORT), "1024"]) as proc:
        base.run.ready(proc)
        yield proc, base.identity(proc.pid)


def difference(end, start):
    return [b - a for a, b in zip(start, end, strict=True)]


def original(root, proc, ids, sample, readings):
    samples = []
    read_clock = base.process_clock

    def server_clock():
        samples.append(readings())
        return sum(samples[-1])

    # Supply the sum for the server only. Keep the driver clock separate.
    def clock(pid):
        return server_clock if pid == proc.pid else read_clock(pid)

    with patch.object(base, "process_clock", clock):
        group = native.cycle(root, proc, ids, sample, PEERS, False, False)
    first, last, closing, drained = samples
    return dict(group, process_cpu_ns=difference(last, first),
                process_close_ns=difference(drained, closing))


def measure(root, arm, pins, cycle=original):
    name = "nginx" if arm == "nginx" else run.key(arm, False)
    with application(root, arm) as (proc, ids):
        require(len(ids) == (3 if arm == "nginx" else 1) and next(iter(ids)) == proc.pid,
                "unexpected worker count or master")
        require(all(base.digest(Path(f"/proc/{pid}/exe")) == pins[name] for pid in ids), "executable")
        clocks = [base.process_clock(pid) for pid in ids]

        def readings():
            return [c() for c in clocks]

        def sample(*, empty=False):
            if empty:
                peers = retained.drained(ids)
            else:
                sockets = [base.run.sample(pid, base.PORT) for pid in ids]
                peers = sum(s["established"] for s in sockets)
                require(peers == PEERS and all(s["listening"] == 1 and not s["duplicates"] and
                        not s["other"] for s in sockets), "incomplete connection set")
                ownership.append([s["established"] for s in sockets])
            return dict(peers=peers, pss=base.pss(ids))

        idle = sample(empty=True)
        if arm == "nginx":
            host.seed()
        else:
            board.seed(base.PORT, run.PAYLOAD)
        retained.drained(ids)
        cycles = []
        start = readings()
        for _ in range(run.GROUPS):
            ownership = []
            before = pace.throttling()
            group = cycle(root, proc, ids, sample, readings)
            delta = pace.throttling()
            delta.subtract(before)
            require(len(ownership) == (2 if cycle is original else 4)
                    and all(x == ownership[0] for x in ownership), "connections moved")
            cycles.append(dict(group, sockets=ownership[0],
                               cgroup=dict(delta), senders=PEERS, interval_ns=pace.clocks.INTERVAL_NS,
                               server_cpus=sorted(pace.SERVER), driver_cpus=sorted(pace.DRIVER)))
        cpu = difference(readings(), start)
        then = time.monotonic_ns()
        time.sleep(run.QUIET_NS / 1e9)
        quiet = time.monotonic_ns() - then
        empty = sample(empty=True)
        require(proc.poll() is None and base.identity(proc.pid) == ids, "server process changed")
    return dict(binary=pins[name], processes=len(ids), settings={}, config=None, idle=idle,
                total_cpu_ns=sum(cpu), process_cpu_ns=cpu, cycles=cycles, quiet_ns=quiet, empty=empty)


def capture(root, cycle=original):
    require(__debug__ and os.sched_getaffinity(0) == SERVER
            and os.getenv("DOTNET_PROCESSOR_COUNT") == "2", "server processors")
    require(not any(k.upper().startswith(("DOTNET_GC", "COMPLUS_", "MALLOC_", "LD_PRELOAD",
                                         "DOTNET_EVENTPIPE")) for k in os.environ), "runtime overrides")
    pins = artifacts(root)
    with (placement("one"), patch.object(pace.clocks, "WAVES", WAVES),
          patch.object(pace.clocks, "summarize", partial(run.deadlines, lanes=PEERS)),
          (root / "trials.jsonl").open("x") as log):
        print(json.dumps(pins), file=log, flush=True)
        for batch, arm in schedule():
            print(batch, arm, flush=True)
            row = dict(batch=batch, arm=arm)
            try:
                quota()
                row.update(measure(root, arm, pins, cycle))
                quota()
            except Exception as error:
                print(json.dumps(dict(row, failed=type(error).__name__)), file=log, flush=True)
                raise
            print(json.dumps(row, separators=(",", ":")), file=log, flush=True)
        require(artifacts(root) == pins, "executable changed")


if __name__ == "__main__":
    os.umask(0o077)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    capture(Path(sys.argv[1]).resolve())
