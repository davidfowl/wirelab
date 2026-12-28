"""Observe the same 1,000 idle connections after warmup and two reuse sweeps."""
from contextlib import ExitStack
import json
import os
from pathlib import Path
import resource
import socket
import sys
import time

from ... import run
from ...first_fill.writer.reconnect.frames.capture import GET, N, PAYLOAD, SLOTS, digest
from comparison.boundary.run import receive


def schedule():
    yield "control", 1
    for number in range(1, 11):
        yield "stock", number
    yield "control", 2


def snapshot(server, command, elapsed):
    server.stdin.write(command + "\n")
    server.stdin.flush()
    data = json.loads(run.line(server))
    if not isinstance(data, dict) or "elapsed_ns" in data:
        raise ValueError("unexpected snapshot")
    return dict(data, elapsed_ns=elapsed)


def observe(server):
    time.sleep(.2)
    before = run.sample(server.pid, run.PORT)
    run.check(before, N)
    samples = [snapshot(server, "start", 0)]
    # Bound elapsed time from below. Exclude the first response and
    # stop each clock before the next command can reach the host.
    start = time.monotonic_ns()
    for delay in (1, 2):
        time.sleep(delay)
        elapsed = time.monotonic_ns() - start
        if elapsed - samples[-1]["elapsed_ns"] < delay * 10**9:
            raise ValueError("short quiet interval")
        samples.append(snapshot(server, "check", elapsed))
    after = run.sample(server.pid, run.PORT)
    run.check(after, N)
    return dict(before=before, after=after, samples=samples)


def measure(root, arm, number):
    host = root / arm / "Store.dll"
    library = host.with_name("Http11.dll")
    row = dict(arm=arm, round=number, library=digest(library), host=digest(host), checked=0, phases=[])
    command = ["dotnet", host, str(run.PORT), str(SLOTS)]
    with run.port_lock(run.PORT), run.child(command) as server, ExitStack() as stack:
        run.ready(server)
        run.store(run.PORT, PAYLOAD)
        peers = []
        for phase in range(3):
            for i in range(N):
                if phase == 0:
                    peer = stack.enter_context(socket.create_connection(("127.0.0.1", run.PORT), timeout=5))
                    peers.append((peer, stack.enter_context(peer.makefile("rb"))))
                peer, reader = peers[i]
                peer.sendall(GET)
                receive(reader, 200, PAYLOAD)
                row["checked"] += 1
            row["phases"].append(observe(server))
    if digest(host) != row["host"] or digest(library) != row["library"]:
        raise ValueError("changed build")
    return row


if __name__ == "__main__":
    if not __debug__ or len(os.sched_getaffinity(0)) != 4 or os.getenv("DOTNET_PROCESSOR_COUNT") != "4":
        raise ValueError("require assertions and four processors")
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    os.umask(0o077)
    root = Path(sys.argv[1]).resolve()
    with (root / "duration.jsonl").open("x") as log:
        for case in schedule():
            print(*case, flush=True)
            print(json.dumps(measure(root, *case), separators=(",", ":")), file=log, flush=True)
