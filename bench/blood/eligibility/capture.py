"""One fresh burst after the owners reset their idle clocks, plus unchanged qualification."""
from contextlib import ExitStack
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryFile
from time import monotonic_ns as now, process_time_ns, sleep
from unittest.mock import patch

from tests.server.admission.handover.run import listener
from tests.server.admission.handover.window.first_accept.retire.refill.qualification.wakeup.pair import capture as prev
from tests.server.admission.handover.window.watch.batch import run

MS = 1_000_000
require = run.require


def schedule(reverse):
    # Keep the paired qualification intact and substitute the new arm
    # for the earlier wake control. Include unpressured, silent and split.
    return [(*args, "age" if arm == "pair" else "pair") for *args, arm in prev.points(reverse)]


def recent(trace=False):
    for order in (0, 1):
        for phase in (20, 70):
            for waiting, returning in ((1, False), (8, False), (1, True)):
                names = ("age_trace",) if trace else ("pair", "age")
                for name in names[::-1] if order else names:
                    yield order, phase, waiting, returning, name


def exercise(row, port, proc, stack):
    clock = run.process_clock(proc.pid)

    def connect():
        client = run.Client(port)
        stack.callback(client.close)
        return client

    owners = []
    for _ in range(8):
        owners.append(connect())
        run.keep(owners[-1].get())
    row["warm"] = now()
    sleep(row["phase"] / 1000)
    row["refresh"] = now()
    for i, owner in enumerate(owners):
        run.keep(owner.get())
        if not i:
            row["oldest"] = now()
            sleep(.010)
    row["ready"] = now()
    require(not any(c.closed() for c in owners), "lost owner")
    row["pss"] = [run.memory(proc.pid, "smaps_rollup", "Pss")]
    peers, stamps = [], []
    row.update(stamps=stamps, start=now())
    before, client_cpu = clock(), process_time_ns()
    for _ in range(row["waiting"]):
        began = now()
        c = connect()
        c.peer.sendall(run.GET)
        stamps.append([began, now(), None])
        peers.append(c)
    if row["returning"]:
        target = row["oldest"] + 120*MS
        row["target"] = target
        sleep(max(0, target-now()) / 1e9)
        row["awake"] = now()
        row["noticed"] = owners[0].closed()
        require(not row["noticed"], "owner closed before return")
        row["attempt"] = now()
        owners[0].peer.sendall(run.GET)
        row["sent"] = now()
        fields = owners[0].reply()
        row.update(verified=now(), announced=fields.get("Connection", "").lower() == "close")
    for i, peer in enumerate(peers):
        run.keep(peer.reply())
        stamps[i][2] = now()
    row.update(server_ns=clock()-before, client_ns=process_time_ns()-client_cpu)
    sleep(run.SETTLE)
    row["closed"] = [i for i, c in enumerate(owners) if c.closed()]
    live = [c for i, c in enumerate(owners) if i not in row["closed"]] + peers
    row["pss"].append(run.memory(proc.pid, "smaps_rollup", "Pss"))
    for peer in live:
        run.keep(peer.get())
    row["reused"] = len(live)
    require(proc.poll() is None, "listener exited")


def wave(root, point):
    order, phase, waiting, returning, name = point
    app = root / name / "examples/blood/probe"
    row = dict(order=order, phase=phase, waiting=waiting, returning=returning, policy=name,
               sha256=sha256(app.read_bytes()).hexdigest())
    os.sched_setaffinity(0, {1})
    with TemporaryFile() as log:
        try:
            with listener(str(app), output=log) as (proc, port), ExitStack() as stack:
                require(proc.args[2:] == ["0", "8"], "wrong connection cap")
                os.sched_setaffinity(0, {0})
                exercise(row, port, proc, stack)
        except (OSError, ValueError, AssertionError) as error:
            row["error"] = repr(error)
        if name.endswith("_trace"):
            log.seek(0)
            row["events"] = [[tag, *map(int, fields)] for tag, *fields in
                             (line.decode().split() for line in log)]
    require(sha256(app.read_bytes()).hexdigest() == row["sha256"], "binary changed")
    return row


def failures(row):
    if "error" in row:
        return [row["error"]]
    problems = []
    if row["closed"] != list(range(row["waiting"])) or row["reused"] != 8:
        problems.append("wrong displacement or missing successor")
    if any(end-start >= run.WINDOW for start, _, end in row["stamps"]):
        problems.append("late admission")
    if row["returning"]:
        if row["stamps"][0][1] > row["target"]:
            problems.append("late setup")
        if row["noticed"] or not row["announced"] or row["verified"]-row["attempt"] >= run.WINDOW:
            problems.append("missing or late announced return")
    return problems


def main(root, mode):
    require(__debug__ and os.sched_getaffinity(0) == {0, 1}, "use CPUs 0 and 1")
    if mode == "delay":
        # Repeat the paired watcher's two 35 ms pauses without changing
        # the original driver, client clocks or one-second target.
        failed = False
        for phase in (0, 40):
            row = prev.collect(root, ("age_delay_trace", phase, False))
            print(json.dumps(row, separators=(",", ":")), flush=True)
            failed |= ("error" in row or row["closed"] != list(range(8)) or row["reused"] != 8
                       or any(c-a >= run.WINDOW for a, _, c in row["stamps"]))
        return int(failed)
    if mode == "controls":
        return prev.capture.controls.run(root, "age")
    if mode in ("first", "reverse"):
        with patch.object(prev.capture, "schedule", schedule):
            return prev.capture.run(root, mode == "reverse")
    require(mode in ("recent", "trace"), "unknown schedule")
    failed = False
    for point in recent(mode == "trace"):
        row = wave(root, point)
        print(json.dumps(row, separators=(",", ":")), flush=True)
        failed |= bool(failures(row))
    return int(failed)


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1]).resolve(), sys.argv[2]))
