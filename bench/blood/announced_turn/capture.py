"""Time an eight-place queue with active owners offering their final replies."""
from contextlib import ExitStack
from hashlib import sha256
import json
import os
from pathlib import Path
import selectors
import socket
import struct
import sys
from tempfile import TemporaryFile
from time import monotonic_ns as now, process_time_ns, sleep

from tests.server.admission.handover.window.first_accept.retire.refill.qualification.wakeup.capture import STAMP, bracket
from ..eligibility.capture import MS, listener, require, run
from .build import EARLY, ORDERED, PLAIN, TRACE

COUNTS = (0, 1, 3, 4, 5, 8)


def points(order):
    if order in ("trace", "trace-reverse"):
        cases = [(TRACE, 20, count) for count in COUNTS]
        return cases if order == "trace" else cases[::-1]
    if order == "review":
        return [(EARLY, 20, count) for count in (4, 3)]
    if order in ("early", "early-reverse", "ordered", "ordered-reverse"):
        arm = EARLY if order.startswith("early") else ORDERED
        base = "reverse" if order.endswith("-reverse") else "first"
        return [(arm, phase, count) for _, phase, count in points(base)]
    require(order in ("first", "reverse"), "unknown order")
    cases = [(PLAIN, phase, count) for phase in (20, 70) for count in COUNTS]
    return cases[::-1] if order == "reverse" else cases


def receive(client):
    # Estimate the kernel time of the first response byte using bracketing
    # samples. Finish the original body and header checks on that socket.
    lo, hi = bracket()
    data, ancillary, flags, _ = client.peer.recvmsg(1, socket.CMSG_SPACE(16), socket.MSG_PEEK)
    peek = now()
    left, right = bracket()
    require(data == b"H" and not flags & socket.MSG_CTRUNC, "missing first byte")
    stamp, = [v for level, kind, v in ancillary if level == socket.SOL_SOCKET and kind == STAMP]
    sec, ns = struct.unpack("=qq", stamp)
    wall = sec*10**9 + ns
    run.keep(client.reply())
    return wall + min(lo, left), wall + max(hi, right), peek, now()


def exercise(row, port, proc, stack, ports):
    clock = run.process_clock(proc.pid)

    def connect():
        client = run.Client(port)
        stack.callback(client.close)
        ports.append(client.peer.getsockname()[1])
        return client

    owners = []
    for _ in range(8):
        owners.append(connect())
        run.keep(owners[-1].get())
    row["warm"] = now()
    sleep(row["phase"]/1000)
    row["refresh"] = now()
    for i, owner in enumerate(owners):
        run.keep(owner.get())
        if i == 0:
            row["oldest"] = now()
            sleep(.010)
    require(not any(c.closed() for c in owners), "lost owner")
    row["pss"] = [run.memory(proc.pid, "smaps_rollup", "Pss")]
    pending = stack.enter_context(selectors.DefaultSelector())
    peers, stamps, returns = [], [], []
    row.update(start=now(), stamps=stamps, returns=returns)
    server, client = clock(), process_time_ns()
    for i in range(8):
        begin = now()
        peer = connect()
        peer.peer.setsockopt(socket.SOL_SOCKET, STAMP, 1)
        peer.peer.sendall(run.GET)
        stamps.append([begin, now()])
        peers.append(peer)
        pending.register(peer.peer, selectors.EVENT_READ, i)
    # Keep verifying independent replies between scheduled returns.
    while pending.get_map() or len(returns) < row["count"]:
        i = len(returns)
        wait = 12
        if i < row["count"]:
            target = row["oldest"] + (120 + 12*i)*MS
            wait = (target-now())/1e9
            if wait <= 0:
                owner = owners[i]
                require(not owner.closed(), "closed before return")
                attempt = now()
                owner.peer.sendall(run.GET)
                sent = now()
                fields = owner.reply()
                verified = now()
                announced = fields.get("Connection", "").lower() == "close"
                returns.append([target, attempt, sent, verified, announced])
                if announced:
                    require(owner.reader.read(1) == b"", "missing final EOF")
                    owner.close()
                    returns[-1].append(now())
                continue
        ready = pending.select(wait)
        require(ready or i < row["count"], "no newcomer progress")
        for key, _ in ready:
            pending.unregister(key.fileobj)
            stamps[key.data].extend(receive(peers[key.data]))
    row.update(server_ns=clock()-server, client_ns=process_time_ns()-client)
    sleep(run.SETTLE)
    closed = [i for i, c in enumerate(owners) if (i < len(returns) and returns[i][4]) or c.closed()]
    row.update(closed=closed, reused=0)
    row["pss"].append(run.memory(proc.pid, "smaps_rollup", "Pss"))
    for peer in peers:
        run.keep(peer.get())
        row["reused"] += 1
    require(proc.poll() is None, "listener exited")


def wave(root, point):
    arm, phase, count = point
    binary = root/arm/"blood"
    row = dict(arm=arm, phase=phase, count=count, sha256=sha256(binary.read_bytes()).hexdigest())
    ports = []
    os.sched_setaffinity(0, {1})
    with TemporaryFile() as output:
        with listener(str(binary), output=output) as (proc, port), ExitStack() as stack:
            require(proc.args[-2:] == ["0", "8"], "wrong limits")
            os.sched_setaffinity(0, {0})
            try:
                exercise(row, port, proc, stack, ports)
            except (ValueError, AssertionError, OSError) as error:
                row["error"] = repr(error)
        output.seek(0)
        require(len(ports) == len(set(ports)), "ambiguous clients")
        events = []
        for line in output:
            tag, *fields = line.decode().split()
            values = list(map(int, fields))
            if tag == "A":
                values[2] = ports.index(values[2]) if values[2] in ports else -1
            events.append([tag, *values])
        if arm == TRACE:
            row["events"] = events
        else:
            require(not events, "unexpected instrumentation")
    return row


def passed(row):
    return ("error" not in row and row["reused"] == 8 and row["closed"] == list(range(8))
            and all(r[4] and r[-1]-r[1] < run.WINDOW for r in row["returns"])
            and all(stamp[-1]-stamp[0] < run.WINDOW for stamp in row["stamps"]))


if __name__ == "__main__":
    require(__debug__ and os.sched_getaffinity(0) == {0, 1}, "pin CPUs 0 and 1 with assertions")
    failed = False
    for case in points(sys.argv[2]):
        result = wave(Path(sys.argv[1]).resolve(), case)
        print(json.dumps(result, separators=(",", ":")), flush=True)
        failed |= not passed(result)
    sys.exit(int(failed))
