"""Measure weak socket targets through idle time and later GETs on the same listener."""
from contextlib import ExitStack, contextmanager
import json
import os
from pathlib import Path
import socket
import sys
import time

from .. import indexed, probe
from ...capture import BODY, GET, boundary, wait
from .... import run
from ....report import require

WIDTH = 4
WARM = 185
GROUPS = 64
REUSES = 512  # Below the 1,000-request lifetime. Rotate the load sockets only.
CHECKPOINTS = (1, 4, 16, GROUPS)


def schedule(middle=False):
    budgets = (512,) if middle else (8, 1024)
    arms = ("stock",) if middle else probe.ARMS
    cases = [(slots, engine, arm, scans) for slots in budgets
             for engine in probe.ENGINES for arm in arms for scans in ("full", "last")]
    for batch, order in enumerate((cases, reversed(cases)), 1):
        for case in order:
            yield batch, *case


@contextmanager
def clients():
    with ExitStack() as stack:
        group = []
        for _ in range(WIDTH):
            peer = stack.enter_context(socket.create_connection(("127.0.0.1", run.PORT), boundary.TIMEOUT))
            group.append((peer, stack.enter_context(peer.makefile("rb"))))
        yield group
        for peer, _ in group:
            peer.shutdown(socket.SHUT_WR)
        for _, reader in group:
            require(not reader.read(1), "unexpected trailing bytes")


def get(group, waves=1):
    checked = 0
    for _ in range(waves):
        for peer, _ in group:
            peer.sendall(GET)
        for _, reader in group:
            boundary.receive(reader, 200, BODY)
            checked += 1
    return checked


def capture(root, batch, slots, engine, arm, scans):
    app = root / arm
    cmd = ["dotnet", app / "weak/Store.dll"] if engine == "jit" else [app / "Probe"]
    samples, visits = [], []
    warm = kept = load = 0

    def record(phase, active, force=False):
        before = run.sample(proc.pid, run.PORT)
        run.check(before, active)
        left = run.counters(proc, "collect" if force else "sample")
        proc.stdin.write("weak\n")
        proc.stdin.flush()
        first, mask = run.line(proc).split()
        right = run.counters(proc, "sample")
        after = run.sample(proc.pid, run.PORT)
        run.check(after, active)
        history = list(map(int, first.split(",")))
        require(history[:len(visits)] == visits, "visit history changed")
        visits[:] = history
        samples.append(dict(phase=phase, elapsedNs=time.monotonic_ns() - start,
                            warm=warm, kept=kept, load=load, before=before, after=after,
                            command="collect" if force else "sample", left=left, right=right, mask=mask))

    with run.port_lock(run.PORT), run.child([*cmd, str(run.PORT), str(slots)]) as proc:
        require(run.line(proc) == "started", "startup")
        wait(proc, 1)
        baseline = run.counters(proc, "sample")
        start = time.monotonic_ns()
        run.store(run.PORT, BODY)
        wait(proc, 1)
        for _ in range(WARM):
            with clients() as group:
                warm += get(group, 2)
        wait(proc, 1)
        if scans == "full":
            record("empty", 0)
        time.sleep(1)
        if scans == "full":
            record("idle", 0)
        # The four retained sockets must serve another GET after every scan.
        with clients() as held:
            kept += get(held)
            if scans == "full":
                record("open", WIDTH)
            for wave in range(1, GROUPS + 1):
                with clients() as group:
                    load += get(group, REUSES)
                kept += get(held)
                if wave in CHECKPOINTS and (scans == "full" or wave == GROUPS):
                    record(wave, WIDTH)
            kept += get(held)
        wait(proc, 1)
        time.sleep(.25)
        record("drained", 0)
        record("forced", 0, True)
        proc.stdin.write("stop\n")
        proc.stdin.flush()
        require(run.line(proc) == "stopped", "graceful stop")
        wait(proc, 0)
        proc.stdin.close()
        require(proc.wait(timeout=boundary.TIMEOUT) == 0, "exit")
    return dict(batch=batch, slots=slots, engine=engine, arm=arm, scans=scans,
                baseline=baseline, samples=samples, visits=visits)


def collect(root, path, middle=False):
    require(__debug__ and len(os.sched_getaffinity(0)) == 4 and os.getenv("DOTNET_PROCESSOR_COUNT") == "4",
            "require assertions and four processors")
    require(not any(k.upper().startswith(("DOTNET_GC", "COMPLUS_GC")) for k in os.environ),
            "unset GC overrides")
    pins = indexed.pins(root)
    with path.open("x") as output:
        print(json.dumps(pins), file=output, flush=True)
        for case in schedule(middle):
            print(*case, flush=True)
            row = capture(root, *case)
            print(json.dumps(row, separators=(",", ":")), file=output, flush=True)
        require(indexed.pins(root) == pins, "binaries changed")


if __name__ == "__main__":
    os.umask(0o077)
    if len(sys.argv) < 3 or sys.argv[3:] not in ([], ["--middle"]):
        raise SystemExit("expected indexed-build-directory rows [--middle]")
    collect(Path(sys.argv[1]).resolve(), Path(sys.argv[2]), "--middle" in sys.argv[3:])
