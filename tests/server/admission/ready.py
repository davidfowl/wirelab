"""Keep a real TCP byte unread across idle selection on Linux (#121)."""
from contextlib import closing
import os
from pathlib import Path
import tempfile
import time

from tests.interop import server
from tests.library.busy_timeline import connection, events, one, ordered, until
from tests.library.idle_slots import Client, EXAMPLES, GET, IDLE_MS
from tests.server.admission.busy_probe import build


def wait_for_probe(log):
    # server() opens and closes a readiness connection. On a one-slot build
    # an early test client could trigger a retirement of that probe itself.
    deadline = time.monotonic() + 10
    while " release 0 0" not in log.read_text():
        if time.monotonic() >= deadline:
            raise TimeoutError("readiness connection still owns the slot")
        time.sleep(.001)


def run(app, log):
    port = EXAMPLES["csharp"][1]
    env = dict(os.environ, HTTP11_BUSY_CASE="ready")
    with log.open("x") as output, server(["dotnet", app, str(port), "1"], port, env=env, stderr=output):
        wait_for_probe(log)
        with closing(Client(port)) as old:
            peer = old.peer.getsockname()[1]
            old.get()
            until(log, peer, "parked")
            old.peer.sendall(GET[:1])
            with closing(Client(port)) as waiter:
                waiter_port = waiter.peer.getsockname()[1]
                waiter.peer.sendall(GET)
                until(log, peer, "read 1")
                suffix = time.monotonic_ns()
                old.get(GET[1:])
                # Give the watcher a fresh idle interval. Never close on
                # behalf of the worker to make room for the waiting client.
                assert old.reader.read(1) == b""
                waiter.reply()
                # A local read can win the race with the post-write marker.
                until(log, waiter_port, "replied")

    rows = list(events(log))
    first = [e for e in rows if e.port == peer]
    second = [e for e in rows if e.port == waiter_port]
    connection(first, 1)
    accepted = connection(second, 1)
    parked = one(first, "parked")
    skipped = min((e for e in first if e.name == "readable"), key=lambda e: e.ns)
    byte = one([e for e in first if e.value == 1], "read")
    initial, finished = sorted(e.ns for e in first if e.name == "replied")
    fresh = one([e for e in first if e.ns >= finished], "idle")
    candidate = one(first, "candidate")
    assert skipped.value == 1 and skipped.extra < fresh.value
    assert candidate.value == fresh.value and candidate.extra - fresh.value >= IDLE_MS
    ordered(initial, parked.ns, skipped.ns, byte.ns, suffix, finished, fresh.ns,
            candidate.ns, one(first, "retire").ns, one(first, "release").ns, accepted.ns)
    print(f"One queued byte preserved, second GET verified, fresh wait {candidate.extra - fresh.value} ticks, waiter served")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("run without -O")
    with tempfile.TemporaryDirectory() as work:
        run(build(Path(work)), Path(work) / "server.log")
