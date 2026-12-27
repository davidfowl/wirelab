"""Hold one callback open and count complete responses on independent sockets."""
import argparse
from contextlib import ExitStack
import csv
import io
from itertools import product
import os
from pathlib import Path
import select
import socket
import subprocess
import sys
import time

from bench.library import memory, process_clock
from conformance.run import HOST, TIMEOUT, child, equal, fetch, fixed, read_exact, reply

INLINE = "DOTNET_SYSTEM_NET_SOCKETS_INLINE_COMPLETIONS"
LOOPS = "DOTNET_SYSTEM_NET_SOCKETS_THREAD_COUNT"
RUNTIMES = {"default": [], "inline": [f"{INLINE}=1"], "single": [f"{INLINE}=1", f"{LOOPS}=1"]}
MODES = ("async", "sync", "yield")
PHASES = ("handler", "producer")
PROBE = fetch(b"/probe", close=True)


def event(proc):
    if not select.select([proc.stdout], [], [], TIMEOUT)[0]:
        raise TimeoutError("missing application event")
    return proc.stdout.readline().decode().strip()


def collect(pending, deadline):
    # Only count an HTTP response that reached EOF within the same deadline.
    # Accumulate partial results so release can still complete a split read.
    while pending and (left := deadline - time.monotonic()) > 0:
        for peer in select.select(list(pending), [], [], left)[0]:
            if time.monotonic() >= deadline:
                return
            data = peer.recv(4096)
            if data:
                pending[peer].extend(data)
                if len(pending[peer]) > 8192:
                    raise ValueError("oversized probe reply")
            else:
                reader = io.BytesIO(pending.pop(peer))
                fixed(reader, b"ok")
                equal(reader.read(), b"", "trailing probe bytes")


def measure(binary, runtime, phase, mode, peers, window):
    with socket.socket() as reserve:
        reserve.bind((HOST, 0))
        address = reserve.getsockname()
    cmd = ["env", *RUNTIMES[runtime], "dotnet", str(binary), str(address[1]), "--dispatch", mode]
    with child(cmd, address[1], stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc, ExitStack() as stack:
        stack.enter_context(proc.stdin)
        equal(event(proc), "ready", "startup")
        cpu = process_clock(proc.pid)

        def warm():
            peer = stack.enter_context(socket.create_connection(address, TIMEOUT))
            with peer.makefile("rb") as reader:
                peer.sendall(fetch(b"/probe"))
                fixed(reader, b"ok")
            return peer

        # Put every socket into a second read. Separate accept time from dispatch.
        owner = warm()
        pending = {warm(): bytearray() for _ in range(peers)}
        owner.sendall(fetch(b"/" + phase.encode(), close=True))
        name, thread, pool = event(proc).split()
        equal(name, "entered", "callback")
        if pool not in ("True", "False"):
            raise ValueError("invalid thread event")
        # An unbuffered view prevents read-ahead from hiding premature body bytes.
        with owner.makefile("rb", buffering=0) as reader:
            if phase == "producer":
                reply(reader, {"status": 200, "length": 4}, b"d")
            before = cpu()
            start = time.monotonic()
            for peer in pending:
                peer.sendall(PROBE)
            deadline = start + window/1000
            collect(pending, deadline)
            if (left := deadline - time.monotonic()) > 0:
                time.sleep(left)
            held_cpu = cpu() - before
            held = time.monotonic() - start
            rss = memory(proc.pid, "smaps_rollup", "Rss")
            stalled = len(pending)
            if select.select([owner], [], [], 0)[0]:
                raise ValueError("owner finished before release")
            release = time.monotonic()
            proc.stdin.write(b"release\n")
            proc.stdin.flush()
            collect(pending, release + TIMEOUT)
            equal(len(pending), 0, "unanswered after release")
            if phase == "producer":
                equal(read_exact(reader, 3), b"one", "producer suffix")
            else:
                fixed(reader, b"done")
            equal(reader.read(1), b"", "owner EOF")
            recovery = time.monotonic() - release
        proc.stdin.write(b"stop\n")
        proc.stdin.flush()
        equal(proc.wait(TIMEOUT), 0, "listener exit")
    return dict(runtime=runtime, phase=phase, wait=mode, probes=peers, window_ms=window,
                complete=peers-stalled, pending=stalled, thread=int(thread), pool=int(pool == "True"),
                observed_ms=round(held*1000, 3), recovery_ms=round(recovery*1000, 3),
                cpu_ns=held_cpu, rss_kib=rss)


def check(binary, peers, window):
    # One socket thread that also continues requests was the worst case for a
    # handler that blocks. Since #295 the listener has its own watch, which
    # leaves a blocked thread behind, so no setting may stall another client.
    # The fixture has a separate release path even if no further HTTP can run.
    for runtime, phase, mode in product(("default", "single"), PHASES, ("async", "sync")):
        trial = measure(binary, runtime, phase, mode, peers, window)
        equal(trial["complete"], peers, f"{runtime} {phase} {mode} probe completions")
        print(runtime, phase, mode, f"{peers}/{peers} completed before release, all recovered")


def report(rows):
    matrix = list(product(RUNTIMES, PHASES, MODES))
    counts = {k: [] for k in matrix}
    workloads = set()
    for row in rows:
        key = (row["runtime"], row["phase"], row["wait"])
        if key not in counts or int(row["trial"]) != len(counts[key]) + 1:
            raise ValueError("missing, duplicate or unknown trial")
        n, window, complete, pending = [int(row[f]) for f in ("probes", "window_ms", "complete", "pending")]
        if (min(n, window, int(row["thread"]), int(row["rss_kib"])) <= 0 or min(complete, pending) < 0
                or complete + pending != n or row["pool"] not in ("0", "1")
                or not float(row["observed_ms"]) >= window or not float(row["recovery_ms"]) >= 0
                or int(row["cpu_ns"]) < 0):
            raise ValueError("inconsistent probe counters")
        workloads.add((n, window))
        counts[key].append(complete)
    if len(workloads) != 1 or len(set(map(len, counts.values()))) != 1:
        raise ValueError("incomplete matrix or different workloads")
    peers, window = workloads.pop()
    trials = len(counts[matrix[0]])
    print(f"Within {window} ms, {trials} trials of {peers} probes per cell")
    print("| Socket dispatch | Callback | Async wait | Sync wait | Yield then sync wait |")
    print("| --- | --- | ---: | ---: | ---: |")
    for runtime, phase in product(RUNTIMES, PHASES):
        totals = [f"{sum(counts[runtime, phase, mode])}/{trials*peers}" for mode in MODES]
        print("| " + " | ".join([runtime, phase, *totals]) + " |")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument("--check", action="store_true", help="require every probe to finish while a handler blocks")
    actions.add_argument("--report", type=Path, help="validate and summarize a recorded CSV")
    parser.add_argument("--binary", type=Path, default=Path("tests/library/csharp/bin/Release/net11.0/Checks.dll"))
    parser.add_argument("--trials", type=int, default=4)
    parser.add_argument("--peers", type=int, default=8)
    parser.add_argument("--window-ms", type=int, default=500)
    args = parser.parse_args()
    if args.report:
        with args.report.open() as file:
            report(csv.DictReader(file))
        sys.exit(0)
    if not 1 <= args.peers <= 126 or not 1 <= args.window_ms <= 5000 or args.trials < 1:
        parser.error("use 1–126 peers, a 1–5000 ms window and positive trials")
    if any(k in os.environ for k in (INLINE, LOOPS)):
        parser.error("unset socket thread and inline completion overrides")
    if args.check:
        check(args.binary, args.peers, args.window_ms)
        sys.exit(0)
    writer = None
    order = list(product(RUNTIMES, PHASES, MODES))
    for trial in range(1, args.trials+1):
        for runtime, phase, mode in order:
            row = dict(trial=trial, **measure(args.binary, runtime, phase, mode, args.peers, args.window_ms))
            if writer is None:
                writer = csv.DictWriter(sys.stdout, fieldnames=list(row), lineterminator="\n")
                writer.writeheader()
            writer.writerow(row)
            sys.stdout.flush()
        order.reverse()
