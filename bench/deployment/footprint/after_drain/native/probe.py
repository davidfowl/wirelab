"""Count surviving Socket objects in separate JIT and Native AOT hosts."""
from contextlib import ExitStack
from hashlib import sha256
import json
import os
from pathlib import Path
import socket
import sys
import time

from ... import run
from ..capture import GET, BODY, boundary, wait
from ..report import CASES

# Add the same 1,000 connections in groups of four with only eight slots.
WORK = (*CASES, (8, 4, 250))
ARMS = ("stock", "clear")
ENGINES = ("jit", "native")
FILES = ("Store", "jit/Http11.dll", "Probe", "weak/Http11.dll",
         "weak/Store.dll", "weak/Store.runtimeconfig.json")


def schedule():
    cases = [(slots, peers, groups, engine, arm)
             for slots, peers, groups in WORK for engine in ENGINES for arm in ARMS]
    for batch, order in enumerate((cases, reversed(cases)), 1):
        for case in order:
            yield batch, *case


def pins(root):
    return {f"{arm}/{name}": sha256((root / arm / name).read_bytes()).hexdigest()
            for arm in ARMS for name in FILES}


def sample(proc, listening=True, peers=0):
    if not peers:
        wait(proc, int(listening))
        time.sleep(.25)
    before = run.sample(proc.pid, run.PORT)
    collected = run.counters(proc, "collect")
    proc.stdin.write("weak\n")
    proc.stdin.flush()
    first, second = run.line(proc).split()
    extra = {}
    if "," in first:
        visits = list(map(int, first.split(",")))
        if len(second) != len(visits) or set(second) - set("01"):
            raise ValueError("bad slot observation")
        total, alive = len(visits), second.count("1")
        extra = dict(visits=visits, mask=second)
    else:
        total, alive = int(first), int(second)
    after = run.sample(proc.pid, run.PORT)
    return dict(before=before, after=after, gc=collected, total=total, alive=alive, **extra)


def traffic(proc, peers, groups):
    run.store(run.PORT, BODY)
    wait(proc, 1)
    checked = 0
    for group in range(groups):
        with ExitStack() as stack:
            clients = []
            for _ in range(peers):
                peer = stack.enter_context(socket.create_connection(("127.0.0.1", run.PORT), boundary.TIMEOUT))
                clients.append((peer, stack.enter_context(peer.makefile("rb"))))
            for wave in range(2000 // (peers * groups)):
                for peer, _ in clients:
                    peer.sendall(GET)
                for _, reader in clients:
                    boundary.receive(reader, 200, BODY)
                    checked += 1
                if group == wave == 0:
                    # Positive control. Every peer must serve another GET
                    # on the same socket after this forced collection.
                    active = sample(proc, peers=peers)
            for peer, _ in clients:
                peer.shutdown(socket.SHUT_WR)
            for _, reader in clients:
                if reader.read(1):
                    raise ValueError("unexpected suffix")
    return dict(active=active, checked=checked)


def capture(root, batch, slots, peers, groups, engine, arm):
    app = root / arm
    cmd = ["dotnet", app / "weak/Store.dll"] if engine == "jit" else [app / "Probe"]
    with run.port_lock(run.PORT), run.child([*cmd, str(run.PORT), str(slots)]) as proc:
        if run.line(proc) != "started":
            raise ValueError("startup")
        ready = sample(proc)
        load = traffic(proc, peers, groups) if peers else None
        empty = sample(proc)
        proc.stdin.write("stop\n")
        proc.stdin.flush()
        if run.line(proc) != "stopped":
            raise ValueError("graceful stop")
        stopped = sample(proc, False)
        proc.stdin.close()
        if proc.wait(timeout=boundary.TIMEOUT):
            raise ValueError("host exit")
        return dict(batch=batch, slots=slots, peers=peers, groups=groups, engine=engine, arm=arm,
                    ready=ready, load=load, empty=empty, stopped=stopped)


if __name__ == "__main__":
    if not __debug__ or len(os.sched_getaffinity(0)) != 4 or os.getenv("DOTNET_PROCESSOR_COUNT") != "4":
        raise ValueError("require assertions and four processors")
    if any(k.upper().startswith(("DOTNET_GC", "COMPLUS_GC")) for k in os.environ):
        raise ValueError("unset GC overrides")
    os.umask(0o077)
    root = Path(sys.argv[1]).resolve()
    identities = pins(root)
    with (root / "weak.jsonl").open("x") as out:
        print(json.dumps(identities), file=out, flush=True)
        for case in schedule():
            print(*case, flush=True)
            print(json.dumps(capture(root, *case), separators=(",", ":")), file=out, flush=True)
        if pins(root) != identities:
            raise ValueError("changed binaries")
