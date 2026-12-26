"""Measure a loopback reader outside the .NET listener. Linux only."""
import argparse
from collections import Counter
from contextlib import ExitStack
from email.utils import format_datetime, parsedate_to_datetime
import json
import math
import os
from pathlib import Path
import shutil
import signal
import socket
from statistics import median
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic_ns, process_time_ns

from ..run import build
from .report import COLUMNS, cycle

SERVER = [0, 1]
READERS = {"overlap": SERVER, "separate": [2, 3]}
FORWARD = [(arm, reader) for reader in READERS for arm in ("stock", "async")]
ORDER = FORWARD + FORWARD[::-1]
# The same shipping binary appears twice in each block. Put the old
# loop first, middle and last on each mask, then reverse the order.
ROTATIONS = [("stock", "async", "async"), ("async", "stock", "async"), ("async", "async", "stock")]
BLOCKS = [(arm, reader) for arms in ROTATIONS for reader in READERS for arm in arms]
REPEAT = BLOCKS + BLOCKS[::-1]
SIGNAL = [("signal" if arm == "stock" else arm, reader) for arm, reader in REPEAT]
POOL = [("pool" if arm == "stock" else arm, reader) for arm, reader in REPEAT]
WARMUPS, CYCLES = 5, 25
BRACKETS = "offered armed receive sent done".split()
PHASES = ["attempt", "accepted", "session"]
HEAD = b"HTTP/1.1 200 OK\r\nDate: "
END = b"\r\nContent-Length: 2\r\n\r\nok"
SIZE = len(HEAD) + 29 + len(END)


def response(peer):
    wire = peer.recv(SIZE, socket.MSG_WAITALL)
    stamp = monotonic_ns()
    if len(wire) != SIZE or not wire.startswith(HEAD) or not wire.endswith(END):
        raise ValueError("incomplete or incorrect response")
    date = wire[len(HEAD):-len(END)].decode("ascii")
    if format_datetime(parsedate_to_datetime(date), usegmt=True) != date:
        raise ValueError("unexpected Date")
    return stamp


def sample(arm, queued, values, phases=False):
    t = cycle(arm, queued, values[:len(COLUMNS)])
    names = BRACKETS + PHASES if phases else BRACKETS
    b = dict(zip(names, values[len(COLUMNS):], strict=True))
    if (any(type(x) is not int for x in b.values())
            or not b["offered"] <= b["armed"] <= 0
            or not b["armed"] <= b["receive"] <= t["reply"]
            or not t["reply"] <= b["sent"] <= b["done"] <= t["joined"]
            # The client sends done only after all queued replies arrive.
            or t["last"] > b["sent"] or t["returned"] > b["done"]):
        raise ValueError("invalid clock bracket")
    if phases:
        earliest = t["setup"] if arm == "stock" else t["publish"]
        if not earliest <= b["attempt"] <= b["accepted"] <= b["session"] <= t["front"]:
            raise ValueError("invalid accept order")
        b["to_attempt"] = b["attempt"] - earliest
        b["accept_time"] = b["accepted"] - b["attempt"]
        b["to_session"] = b["session"] - b["accepted"]
        b["to_handler"] = t["front"] - b["session"]
    return t | b


def exchange(child, arm, queued, phases):
    port = int(child.stdout.readline())
    if sorted(os.sched_getaffinity(child.pid)) != SERVER:
        raise RuntimeError("unexpected server affinity")
    with ExitStack() as stack:
        peers = []
        for i in range(queued):
            peer = stack.enter_context(socket.create_connection(("127.0.0.1", port)))
            peers.append(peer)
            host = b"head" if i == 0 else b"test"
            peer.sendall(b"GET / HTTP/1.1\r\nHost: " + host + b"\r\n\r\n")
        armed = monotonic_ns()
        child.stdin.write("armed\n")
        child.stdin.flush()
        receive = monotonic_ns()
        reply = response(peers[0])
        for peer in peers[1:]:
            response(peer)
        for peer in peers:
            peer.shutdown(socket.SHUT_WR)
        sent = monotonic_ns()
        child.stdin.write("done\n")
        child.stdin.flush()
        events = json.loads(child.stdout.readline())
        for peer in peers:
            if peer.recv(1):
                raise ValueError("bytes after response")
    events.update(armed=armed, receive=receive, reply=reply, sent=sent)
    start = events["start"]
    columns = COLUMNS + BRACKETS + (PHASES if phases else [])
    values = [events[k] - start if events[k] else None for k in columns]
    sample(arm, queued, values, phases)
    return values


def measure(binary, run, arm, reader, phases):
    os.sched_setaffinity(0, READERS[reader])
    command = ["taskset", "-c", ",".join(map(str, SERVER)), "dotnet", binary]
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as child:
        try:
            for queued in (1, 128):
                for _ in range(WARMUPS):
                    exchange(child, arm, queued, phases)
                cpu = process_time_ns()
                samples = [exchange(child, arm, queued, phases) for _ in range(CYCLES)]
                cpu = process_time_ns() - cpu
                row = json.loads(child.stdout.readline())
                row.update(run=run, arm=arm, reader=reader, server=SERVER,
                           client=sorted(os.sched_getaffinity(0)), clientCpuNs=cpu,
                           columns=COLUMNS + BRACKETS + (PHASES if phases else []), samples=samples)
                print(json.dumps(row, separators=(",", ":")), flush=True)
            if child.wait(timeout=15) or child.stdout.read():
                raise RuntimeError("unexpected listener exit")
        finally:
            if child.poll() is None:
                child.kill()


def timeout(signum, frame):
    raise TimeoutError("listener comparison timed out")


def capture(order, phases, *, registration=False):
    if os.environ.get("DOTNET_PROCESSOR_COUNT") != "2":
        raise SystemExit("Set DOTNET_PROCESSOR_COUNT=2")
    affinity = os.sched_getaffinity(0)
    if not set(SERVER + READERS["separate"]) <= affinity:
        raise SystemExit("Need CPUs 0 through 3")
    with TemporaryDirectory() as tmp:
        apps = {}
        for arm in dict.fromkeys(arm for arm, _ in order):
            with TemporaryDirectory() as work:
                suffix = "-register" if registration else "-phases" if phases else ""
                binary = build(Path(work) / arm, "Listener", arm + suffix)
                apps[arm] = shutil.copytree(binary.parent, Path(tmp) / arm) / binary.name
        previous = signal.signal(signal.SIGALRM, timeout)
        try:
            for run, (arm, reader) in enumerate(order):
                print(run, arm, reader, file=sys.stderr, flush=True)
                signal.alarm(180)
                measure(apps[arm], run, arm, reader, phases)
                signal.alarm(0)
        finally:
            signal.alarm(0)
            signal.signal(signal.SIGALRM, previous)
            os.sched_setaffinity(0, affinity)


def checked(rows, order, phases=False):
    expected = ((i, arm, reader, q) for i, (arm, reader) in enumerate(order) for q in (1, 128))
    for row, point in zip(rows, expected, strict=True):
        if (tuple(row[k] for k in ("run", "arm", "reader", "queued")) != point
                or row["client"] != READERS[row["reader"]] or row["server"] != SERVER
                or row["columns"] != COLUMNS + BRACKETS + (PHASES if phases else []) or row["slots"] != 128
                or row["warmups"] != WARMUPS or row["cycles"] != CYCLES
                or len(row["samples"]) != CYCLES):
            raise ValueError("wrong comparison group")
        if not all(type(row[k]) in (int, float) and math.isfinite(row[k]) and row[k] > 0
                   for k in ("processAllocatedBytes", "processCpuMs", "clientCpuNs")):
            raise ValueError("invalid process totals")
        yield row, [sample(row["arm"], row["queued"], s, phases) for s in row["samples"]]


def direction(control, a, b):
    """Require both gaps to exceed the spread between identical binaries."""
    spread = abs(a - b)
    if min(a, b) - control > spread:
        return "later"
    if control - max(a, b) > spread:
        return "earlier"
    return "unclear"


def compare(groups):
    # checked() enforces the exact process order and alternating queue sizes.
    for queued in (1, 128):
        for reader in READERS:
            selected = [(row["arm"], times) for row, times in groups
                        if row["queued"] == queued and row["reader"] == reader]
            keys = ["front", "write", "reply", "last"]
            if "attempt" in selected[0][1][0]:
                keys += ["attempt", "accepted", "accept_time", "to_session", "to_handler"]
            if "registration_ns" in selected[0][1][0]:
                keys += ["registration_ns", "bytes"]
            for key in keys:
                counts = Counter()
                for i in range(0, len(selected), 3):
                    block = selected[i:i + 3]
                    control, = [median(t[key] for t in times) for arm, times in block if arm != "async"]
                    a, b = [median(t[key] for t in times) for arm, times in block if arm == "async"]
                    counts[direction(control, a, b)] += 1
                yield queued, reader, key, counts


def summary(groups):
    print("reader arm (128 queued) | median of process medians in us")
    print("setup, publication, front, start of write, reply, last, setup to publication,"
          " publication (control: setup) to front, write resumption to reply")
    for reader in READERS:
        for arm in dict.fromkeys(row["arm"] for row, _ in groups):
            selected = [ts for row, ts in groups if row["queued"] == 128
                        and row["reader"] == reader and row["arm"] == arm]

            def us(end, start=None):
                if arm == "stock" and "publish" in (end, start):
                    return "-"
                values = [median(t[end] - (t[start] if start else 0) for t in ts) for ts in selected]
                return round(median(values) / 1000, 1)

            print(reader, arm, *(us(k) for k in ("setup", "publish", "front", "write", "reply", "last")),
                  us("publish", "setup"), us("front", "setup" if arm == "stock" else "publish"),
                  us("reply", "written"))
            if "attempt" in selected[0][0]:
                print("  setup or release to attempt, accept, to session, to handler",
                      *(us(k) for k in ("to_attempt", "accept_time", "to_session", "to_handler")))
            totals = [row for row, _ in groups if row["queued"] == 128 and row["reader"] == reader
                      and row["arm"] == arm]
            print("  median server CPU ms, managed bytes, p95 reply us",
                  round(median(row["processCpuMs"] / CYCLES for row in totals), 3),
                  round(median(row["processAllocatedBytes"] / CYCLES for row in totals)),
                  round(median(sorted(t["reply"] for t in ts)[-2] for ts in selected) / 1000, 1))
    print("receive after start, receive after write start, reply before write resumption")
    print(sum(t["receive"] > 0 for _, times in groups for t in times),
          sum(t["receive"] > t["write"] for _, times in groups for t in times),
          sum(t["reply"] < t["written"] for _, times in groups for t in times))


def report(rows, order, phases):
    groups = list(checked(rows, order, phases))
    print("run arm reader queued | median us to front, write, written, reply, last | paired reply - written"
          " | p95 reply, last | server ms, bytes, client ms per cycle | receive after start, after write")
    for row, times in groups:
        def us(key, tail=False):
            values = sorted(t[key] for t in times)
            return round((values[-2] if tail else median(values)) / 1000, 1)

        print(row["run"], row["arm"], row["reader"], row["queued"],
              *(us(k) for k in ("front", "write", "written", "reply", "last")),
              round(median(t["reply"] - t["written"] for t in times) / 1000, 1),
              us("reply", True), us("last", True),
              round(row["processCpuMs"] / CYCLES, 3), round(row["processAllocatedBytes"] / CYCLES),
              round(row["clientCpuNs"] / CYCLES / 1e6, 3),
              sum(t["receive"] > 0 for t in times), sum(t["receive"] > t["write"] for t in times))

    summary(groups)
    if order in (REPEAT, SIGNAL, POOL):
        print("queued reader mark | shipping later, earlier or unclear vs", order[0][0])
        for queued, reader, key, counts in compare(groups):
            print(queued, reader, key, counts["later"], counts["earlier"], counts["unclear"])


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--replay", type=Path)
    plan = cli.add_mutually_exclusive_group()
    plan.add_argument("--pool", action="store_true", help="compare pooled workers with two shipping runs")
    plan.add_argument("--signal", action="store_true", help="compare per-slot decisions with two shipping runs")
    plan.add_argument("--repeat", action="store_true", help="include identical binary controls")
    cli.add_argument("--phases", action="store_true", help="trace acceptance on the front socket")
    args = cli.parse_args()
    order = POOL if args.pool else SIGNAL if args.signal else REPEAT if args.repeat else ORDER
    if args.replay:
        report(map(json.loads, args.replay.read_text().splitlines()), order, args.phases)
    else:
        capture(order, args.phases)
