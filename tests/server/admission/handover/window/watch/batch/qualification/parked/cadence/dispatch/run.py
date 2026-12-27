"""Uninstrumented bursts including two clients that wait for a third reply."""
import argparse
from contextlib import ExitStack
from hashlib import sha256
import json
import os
from pathlib import Path
import select
import socket
from time import monotonic_ns as now, process_time_ns, sleep

from bench.library import memory, process_clock
from tests.interop import server
from tests.library.idle_slots import Client, GET, SETTLE
from ..... import controls
from .....run import keep, trial, WINDOW
from .....replay import require

POLICIES = ("guarded", "direct", "single")
CASES = ((16, 3, "whole"), (16, 3, "partial"), (16, 3, "silent"), (8, 8, "whole"), (512, 65, "whole"))


def schedule():
    for block in (0, 1):
        for slots, waiting, case in CASES:
            for policy in POLICIES if block == 0 else POLICIES[::-1]:
                yield block, slots, waiting, case, policy


def held(binary, prefix):
    # Match the original 16/3 setup, withholding two final bytes (or
    # both whole GETs) until the last client's own GET has succeeded.
    with socket.socket() as pick:
        pick.bind(("127.0.0.1", 0))
        port = pick.getsockname()[1]
    os.sched_setaffinity(0, {1})
    with server([str(binary), str(port), "0", "16"], port) as proc, ExitStack() as stack:
        os.sched_setaffinity(0, {0})
        clock = process_clock(proc.pid)
        sleep(SETTLE)

        def connect():
            c = Client(port)
            stack.callback(c.close)
            return c

        owners = []
        begin = now()
        for i in range(16):
            owner = connect()
            keep(owner.get())
            owners.append(owner)
            if i == 0:
                sleep(.020)
        warm = now()
        sleep(SETTLE)
        require(not any(c.closed() for c in owners), "lost incumbent")
        before = memory(proc.pid, "smaps_rollup", "Pss")
        new, stamps = [], []
        start, cpu = now(), clock()
        for i in range(3):
            attempt = now() - start
            client = connect()
            data = GET if i == 2 else prefix
            if data:
                client.peer.sendall(data)
            stamps.append([attempt, now() - start, None])
            new.append(client)
        keep(new[2].reply())
        stamps[2][2] = now() - start
        readable, _, _ = select.select([c.peer for c in new[:2]], [], [], 0)
        require(not readable, "early reply or EOF")
        suffix = []
        for client in new[:2]:
            sent = now() - start
            client.peer.sendall(GET[len(prefix):])
            suffix.append([sent, now() - start])
        for i in range(2):
            keep(new[i].reply())
            stamps[i][2] = now() - start
        cost = clock() - cpu
        sleep(SETTLE)
        closed = [i for i, owner in enumerate(owners) if owner.closed()]
        live = [owner for i, owner in enumerate(owners) if i not in closed] + new
        after = memory(proc.pid, "smaps_rollup", "Pss")
        for client in live:
            keep(client.get())
        require(proc.poll() is None, "server exited")
        return dict(stamps=stamps, warm_ns=warm - begin, idle_ns=start - warm,
                    held_bytes=len(GET) - len(prefix), suffix=suffix,
                    closed=closed, reused=len(live), server_ns=cost, pss_kib=[before, after],
                    peak_kib=memory(proc.pid, "status", "VmHWM"))


def burst(work, point):
    block, slots, waiting, case, policy = point
    binary = work / policy / "examples/blood/probe"
    row = dict(block=block, slots=slots, waiting=waiting, case=case, policy=policy,
               sha256=sha256(binary.read_bytes()).hexdigest())
    start, client = now(), process_time_ns()
    try:
        if case == "whole":
            row.update(trial(binary, slots, waiting))
        else:
            row.update(held(binary, GET[:-1] if case == "partial" else b""))
    except (ValueError, OSError, AssertionError) as error:
        # The original keep() check aborts on an announcement. Record a
        # failed case without inventing clocks, then run the other cases.
        row["error"] = f"{type(error).__name__}: {error}"
    row.update(client_ns=process_time_ns() - client, elapsed_ns=now() - start)
    return row


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("--controls", action="store_true")
    args = parser.parse_args()
    require(__debug__ and os.sched_getaffinity(0) == {0, 1}, "pin to 0,1 with assertions")
    work = args.work.resolve()
    if args.controls:
        raise SystemExit(controls.run(work, "direct"))
    failed = False
    for point in schedule():
        result = burst(work, point)
        print(json.dumps(result, separators=(",", ":")), flush=True)
        failed |= ("error" in result or len(result["closed"]) != result["waiting"]
                   or any(end - start >= WINDOW for start, _, end in result["stamps"]))
    raise SystemExit(int(failed))
