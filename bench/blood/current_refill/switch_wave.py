"""Change the oldest eligible Blood client without another departure (#303).

After the donor hands over, A can start a request during confirmation.
B then needs its own chance to return. In the quiet control A must retire.
The waiter and B run independently of the client watching for the notice.
"""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from hashlib import sha256
import os
from select import select
from tempfile import TemporaryFile
from time import monotonic_ns, sleep

from tests.library.idle_slots import Client, GET, LIMIT, admitted
from tests.server.admission.handover.clock.replay import require
from tests.server.admission.handover.run import listener
from tests.server.admission.handover.window.reuse import reuse

MS = 1_000_000


def marks(stream, *, live=False):
    raw = os.pread(stream.fileno(), 65536, 0)
    require(len(raw) < 65536, "trace overflow")
    events = []
    for line in raw.splitlines(keepends=True):
        if live and not line.endswith(b"\n"):
            break
        tag, *data = line.split()
        require(line.endswith(b"\n") and tag in (b"N", b"R", b"C") and len(data) == 6,
                "incomplete or unexpected trace")
        events.append([tag.decode(), *map(int, data)])
    return events


def prefix(a, row, stream):
    if row["marked"]:
        until = monotonic_ns() + 1_000_000_000
        while not any(event[0] == "N" and event[2] > 0 for event in marks(stream, live=True)):
            require(monotonic_ns() < until, "missing post-handover notice")
            sleep(.0005)
        row["noticed_ns"] = monotonic_ns()
    else:
        row["prefix_target_ns"] = row["initial"][1] + 940 * MS
        sleep(max(0, row["prefix_target_ns"] - monotonic_ns()) / 1e9)
    row["prefix_send_ns"] = monotonic_ns()
    a.peer.sendall(GET[:1])
    row["prefix_sent_ns"] = monotonic_ns()


def wait(port, row):
    timing = {}
    try:
        elapsed = admitted(port, trace=timing)
        row.update(duration_ms=elapsed * 1000, waiter_ok=elapsed < LIMIT)
    finally:
        if "start" in timing:
            row["starts"].append(timing["start"])
        row.update({k + "_ns": v for k, v in timing.items() if k != "port"})


def wave(port, row, stream):
    with ExitStack() as stack:
        def connect():
            row["starts"].append(monotonic_ns())
            return stack.enter_context(Client(port))

        def owner():
            client = connect()
            require(client.get().get("Connection", "").lower() != "close", "initial close")
            row["initial"].append(monotonic_ns())
            return client

        donor = owner()
        sleep(.110)
        a = owner()
        sleep(.040)
        b = owner()
        sleep(.010)
        others = [owner() for _ in range(5)]
        ninth = connect()
        cut = len(GET) // 2
        ninth.peer.sendall(GET[:cut])
        row["partial_ns"] = monotonic_ns()
        require(donor.get().get("Connection", "").lower() == "close", "missing first handover")
        row["first_ns"] = monotonic_ns()
        donor.close()

        if row["swap"]:
            row["target_ns"] = row["initial"][2] + 950 * MS
            with ThreadPoolExecutor(max_workers=2) as pool:
                tenth = pool.submit(wait, port, row)
                returning = pool.submit(reuse, b, row)
                prefix(a, row, stream)
                tenth.result()
                returning.result()
            survivor, rest = a, GET[1:]
        else:
            wait(port, row)
            require(select([a.peer], [], [], LIMIT)[0] and a.reader.read(1) == b"", "missing EOF on A")
            row["eof_ns"] = monotonic_ns()
            survivor, rest = b, GET

        # Keep the very same sockets, even after a failed attempt on B.
        for client, data in [(survivor, rest), (ninth, GET[cut:]), *((c, GET) for c in others)]:
            client.get(data)
            row["checks_ns"].append(monotonic_ns())
            row["checked"] += 1


def verdict(row):
    if "failure" in row or not row["waiter_ok"] or row["checked"] != 7:
        return False
    if not row["swap"]:
        return "eof_ns" in row
    return "reuse_error" not in row and "reuse_reply_ns" in row and row.get("announced") is True


def run(app, swap=True, *, marked=True):
    require(__debug__, "enable assertions for the HTTP client")
    digest = sha256(app.read_bytes()).hexdigest()
    row = dict(sha256=digest, swap=swap, marked=marked, starts=[], initial=[],
               waiter_ok=False, checked=0, checks_ns=[], marks=[])
    with TemporaryFile() as stream:
        try:
            with listener(str(app), output=stream) as (proc, port):
                require(proc.args[2:] == ["0", "8"], "wrong capacity")
                wave(port, row, stream)
        except (AssertionError, ValueError, OSError) as error:
            row["failure"] = repr(error)
        row["marks"] = marks(stream)
    require(marked or not row["marks"], "unexpected diagnostic output")
    require(sha256(app.read_bytes()).hexdigest() == digest, "binary changed")
    row["passed"] = verdict(row)
    return row
