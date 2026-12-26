"""Exercise ten original sockets repeatedly on one native listener."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from hashlib import sha256
import json
import os
from pathlib import Path
from select import select
from tempfile import TemporaryFile
from time import monotonic_ns, sleep

from bench.library import memory, process_clock
from tests.library.idle_slots import Client, GET, IDLE_MS, LIMIT, admitted
from tests.server.shutdown.competition import competition
from ....clock.replay import require
from ....run import listener
from ...reuse import reuse
from .streams import normalize

DELAYS = (0, 350, 400, 550)


def cases(block, shifted):
    points = [(550, 0), (550, 200)] if shifted else [(delay, 0) for delay in DELAYS]
    return points if block == 0 else points[::-1]


def schedule():
    arms = [("current", "plain"), ("current", "probe"), ("gap", "probe"), ("gap", "plain")]
    for block in range(2):
        for busy in (False, True) if block == 0 else (True, False):
            for policy, kind in arms if busy == bool(block) else reversed(arms):
                yield block, busy, policy, kind


def wave(port, row):
    ports = []
    with ExitStack() as stack:
        def connect():
            row["starts"].append(monotonic_ns())
            client = Client(port)
            ports.append(client.peer.getsockname()[1])
            stack.callback(client.close)
            return client

        def persistent():
            c = connect()
            require(c.get().get("Connection", "").lower() != "close", "initial close")
            row["initial"].append(monotonic_ns())
            return c

        first = persistent()
        sleep(IDLE_MS / 1000 + .01)
        oldest = persistent()
        row["initial_ns"] = row["initial"][-1]
        sleep(.01)
        others = [persistent() for _ in range(6)]
        if row.get("pause_ms"):
            row["pause_start_ns"] = monotonic_ns()
            sleep(row["pause_ms"] / 1000)
        ninth = connect()
        split = len(GET) // 2
        ninth.peer.sendall(GET[:split])
        row["partial_ns"] = monotonic_ns()
        require(first.get().get("Connection", "").lower() == "close", "missing first handover")
        row["first_ns"] = monotonic_ns()
        first.close()

        timing = {}
        with ThreadPoolExecutor(max_workers=1) as executor:
            if row["delay_ms"]:
                row["target_ns"] = row["initial_ns"] + row["delay_ms"] * 1_000_000
                attempt = executor.submit(reuse, oldest, row)
            seconds = admitted(port, timing)
            if row["delay_ms"]:
                attempt.result()
        ports.append(timing.pop("port"))
        row["starts"].append(timing["start"])
        row.update({k + "_ns": stamp for k, stamp in timing.items()})
        row.update(duration_ms=seconds * 1000, waiter_ok=seconds < LIMIT)

        # Only peer 2 may have given way. Require EOF on that same socket
        # or an announced final reply from reuse(), never a replacement.
        if "reuse_reply_ns" not in row:
            require(select([oldest.peer], [], [], LIMIT)[0] and oldest.closed(), "missing end on peer 2")
            row["end_ns"] = monotonic_ns()
        else:
            require(row["announced"], "missing close on reuse")
        require(not select([c.peer for c in [ninth, *others]], [], [], 0)[0], "extra peer ended")

        # Complete the partial GET and make every surviving peer prove
        # it can still exchange a request on its original connection.
        row["resume_ns"] = monotonic_ns()
        ninth.get(GET[split:])
        row["checked"] = [monotonic_ns()]
        for client in others:
            client.get()
            row["checked"].append(monotonic_ns())
    return ports


def drain(log, offset, count):
    until = monotonic_ns() + 2_000_000_000
    while monotonic_ns() < until:
        size = os.fstat(log.fileno()).st_size
        data = os.pread(log.fileno(), size - offset, offset)
        if data.endswith(b"\n") and data.count(b" leave ") >= count:
            return size, data.decode().splitlines()
        sleep(.001)
    raise ValueError("incomplete log")


def run(binary, point, shifted):
    block, busy, policy, kind = point
    result = dict(block=block, busy=busy, policy=policy, kind=kind, waves=[])
    traced = kind == "probe"
    with competition(busy), TemporaryFile() as log, listener(str(binary), output=log) as (process, port):
        if traced:
            offset, _ = drain(log, 0, 1)  # readiness connection
        clock = process_clock(process.pid)
        start, cpu = monotonic_ns(), clock()
        for delay, pause in cases(block, shifted):
            row = dict(delay_ms=delay, starts=[], initial=[], passed=False)
            if shifted:
                row["pause_ms"] = pause
            result["waves"].append(row)
            try:
                ports = wave(port, row)
                if traced:
                    offset, lines = drain(log, offset, 10)
                    row["events"] = normalize(lines, ports)
                row["passed"] = row["waiter_ok"] and "reuse_error" not in row
            except (ValueError, OSError, KeyError, AssertionError) as exc:
                row["error"] = str(exc) or type(exc).__name__
                break
        result.update(elapsed_ns=monotonic_ns() - start, server_ns=clock() - cpu,
                      peak_kib=memory(process.pid, "status", "VmHWM"))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("--shifted", action="store_true", help="vary handover timing at fixed return time")
    args = parser.parse_args()
    require(__debug__, "enable assertions")
    cpu = min(os.sched_getaffinity(0))
    os.sched_setaffinity(0, {cpu})
    failed = False
    for point in schedule():
        binary = args.work.resolve() / point[2] / point[3] / "examples/blood/probe"
        result = run(binary, point, args.shifted)
        result.update(cpu=cpu, sha256=sha256(binary.read_bytes()).hexdigest())
        print(json.dumps(result, separators=(",", ":")), flush=True)
        failed |= any(not row["passed"] for row in result["waves"])
    raise SystemExit(int(failed))


if __name__ == "__main__":
    main()
