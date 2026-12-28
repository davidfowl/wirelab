"""Sample one public listener across startup, traffic, drain and graceful stop."""
from contextlib import ExitStack
from hashlib import sha256
import json
import os
import select
from pathlib import Path
import socket
import sys
import time

from .. import run
from ..first_fill.checked.native.check import GET, BODY, boundary
from .report import schedule


def wait(proc, listening):
    expected = dict(listening=listening, established=0, other=0, duplicates=0)
    until = time.monotonic() + boundary.TIMEOUT
    while run.sample(proc.pid, run.PORT) != expected:
        if proc.poll() is not None or time.monotonic() >= until:
            raise TimeoutError("listener did not reach requested state")
        time.sleep(.01)


def observe(root, proc, listening):
    wait(proc, listening)
    # Allow completed disconnects to return to the queue. The reader
    # independently counts outstanding operations inside the dump.
    time.sleep(.25)
    before = run.sample(proc.pid, run.PORT)
    natural = run.counters(proc, "sample")
    collected = run.counters(proc, "collect")
    stats = run.inspect(root, proc, [])
    # Linux createdump shares the target stdout. Drain its completed
    # log before requesting another sample. Never save dump paths.
    while select.select([proc.stdout], [], [], 0)[0]:
        if not os.read(proc.stdout.fileno(), 4096):
            raise ValueError("host exited during dump")
    after = run.sample(proc.pid, run.PORT)
    return dict(before=before, after=after, natural=natural, collected=collected,
                **{key: stats[key] for key in ("buffers", "accepts", "census", "previous", "serverGC")})


def traffic(proc, peers, groups):
    run.store(run.PORT, BODY)
    wait(proc, 1)
    checked = 0
    start = run.process_clock(proc.pid)
    cpu = start()
    for group in range(groups):
        with ExitStack() as stack:
            clients = []
            for _ in range(peers):
                peer = stack.enter_context(socket.create_connection(("127.0.0.1", run.PORT), boundary.TIMEOUT))
                clients.append((peer, stack.enter_context(peer.makefile("rb"))))
            for wave in range(2000 // (peers * groups)):
                for peer, reader in clients:
                    peer.sendall(GET)
                for peer, reader in clients:
                    boundary.receive(reader, 200, BODY)
                    checked += 1
                if wave == 0 and group == 0:
                    peak = run.sample(proc.pid, run.PORT)
                    run.check(peak, peers)
            for peer, reader in clients:
                peer.shutdown(socket.SHUT_WR)
            for peer, reader in clients:
                if reader.read(1):
                    raise ValueError("unexpected suffix")
    wait(proc, 1)
    return dict(peak=peak, checked=checked, cpu_ns=start() - cpu)


def capture(root, slots, peers, groups):
    with run.port_lock(run.PORT), run.child(["dotnet", root / "host/Store.dll", str(run.PORT), str(slots)]) as proc:
        if run.line(proc) != "started":
            raise ValueError("startup")
        ready = observe(root, proc, 1)
        load = traffic(proc, peers, groups) if peers else None
        empty = observe(root, proc, 1)
        proc.stdin.write("stop\n")
        proc.stdin.flush()
        if run.line(proc) != "stopped":
            raise ValueError("graceful stop")
        stopped = observe(root, proc, 0)
        proc.stdin.close()
        if proc.wait(timeout=boundary.TIMEOUT):
            raise ValueError("host exit")
        return dict(ready=ready, load=load, empty=empty, stopped=stopped)


if __name__ == "__main__":
    if not __debug__ or len(os.sched_getaffinity(0)) != 4 or os.getenv("DOTNET_PROCESSOR_COUNT") != "4":
        raise ValueError("require assertions and four processors")
    if any(k.upper().startswith(("DOTNET_GC", "COMPLUS_GC")) for k in os.environ):
        raise ValueError("unset GC overrides")
    os.umask(0o077)
    root = Path(sys.argv[1]).resolve()
    files = ("host/Http11.dll", "host/Store.dll", "host/Store.runtimeconfig.json", "reader/Reader.dll")
    def pins():
        return {arm + "/" + f: sha256((root / arm / f).read_bytes()).hexdigest()
                for arm in ("stock", "clear") for f in files}

    with (root / "heap.jsonl").open("x") as out:
        identities = pins()
        print(json.dumps(identities), file=out, flush=True)
        for batch, slots, peers, groups, arm in schedule():
            print(batch, slots, peers, groups, arm, flush=True)
            result = capture(root / arm, slots, peers, groups)
            row = dict(batch=batch, slots=slots, peers=peers, groups=groups, arm=arm, **result)
            print(json.dumps(row, separators=(",", ":")), file=out, flush=True)
        if pins() != identities:
            raise ValueError("changed artifacts")
