"""Keep every pressure workload and locate late first replies on the original clock."""
from pathlib import Path
import subprocess
import sys

from tests.server.admission.handover.window.watch.batch.qualification.parked import check
from tests.server.admission.handover.window.first_accept.retire.refill.qualification.wakeup.pair import replay as pair
from .capture import ARM, PHASES, require

HERE = Path(__file__).parent
MS = pair.MS
HELLO = "dc6ad5fec12529d8c85312c6f1baf9ef9789c155acc387a1fdbde74f7753bfc8"
DELAY = "c3fff69a7c9374291c2803d1071eb086d4502bed61a95ba134b84668965d7fe2"


def delayed(row, phase, points, waits):
    require(row["phase"] == phase and not row["paused"] and row["idle_ns"] >= (300+phase)*MS, "setup")
    late = pair.wake.verify(row, (0, 8, 8, "whole", ARM), {ARM: DELAY})
    require("error" not in row, "incomplete trace")
    require(len(row["stamps"]) == len(row["kernel"]) == 8, "missing arrival")
    schedule = []
    pair.trace(row, schedule, waits)
    points.extend(schedule)
    # A late poll could by itself account for 35 ms after the deadline.
    # Check the additional interval after it actually returned.
    wakes = {e[1]: e[-1] for e in row["events"] if e[0] == "P"}
    turns = [e[1] for e in row["events"] if e[0] == "T"]
    for (_, _, following, due, _), turn in zip(schedule, turns[:-1], strict=True):
        require(following - max(due, wakes[turn]) >= 35*MS, "missing post-poll delay")
    accepts = pair.accepted(row["events"])
    workers = {(e[1], e[2]): e[3] for e in row["events"] if e[0] == "W"}
    warm = row["start"] - row["idle_ns"]
    # The readiness connection has no GET. Require it dispatched by warmup,
    # without assuming it had finished before the first owner's accept.
    require(workers[tuple(accepts[0][:2])] <= warm, "startup after warmup")
    ends = [a[-1] for a in accepts[2:9]] + [warm]
    for owner, end in zip(accepts[1:9], ends, strict=True):
        require(workers[tuple(owner[:2])] <= end, "late incumbent worker")
    clients = accepts[9:]
    # The took stamp precedes listener.socket.with and the accept call.
    result = []
    for (_, _, _, took), (begin, sent, end), kernel in zip(
            clients, row["stamps"], row["kernel"], strict=True):
        start = row["start"] + begin
        result.append((sent-begin, took-start, kernel[0]-start, end-begin))
    return late, result


def bounds(row, schedule):
    accepts = pair.accepted(row["events"])[9:]
    first = schedule[0][0]
    last = accepts[-1][-1]
    times = [(a[1], p[1]) for a, p in zip(accepts[:-1], schedule, strict=True)]
    line = " ".join(map(str, [first, last, *(v for t in times for v in t)]))
    output = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", HERE/"Floor.lean"],
                                     input=line+"\n", text=True, timeout=90)
    ideal, observed = map(int, output.split())
    require(ideal == first+995*MS and observed == first+750*MS+sum(f-a for a, f in times)
            and ideal <= observed <= last, "wrong lower bound")
    start = row["start"] + row["stamps"][-1][0]
    return ideal-start, observed-start


def review(root):
    for file in ("bursts.jsonl", "wide-controls.jsonl"):
        require(all(r["sha256"] == HELLO for r in pair.read(root/file)), "wrong example")
    failures = check.review(root)
    failures.extend(delays(root/"delay.jsonl"))
    if root.resolve() == HERE.resolve():
        failures.extend(delays(root/"repeat.jsonl"))
    return failures


def delays(file):
    print(file.name)
    failures = []
    points, waits = [], []
    for row, phase in zip(pair.read(file), PHASES, strict=True):
        steps = []
        late, costs = delayed(row, phase, steps, waits)
        points.extend(steps)
        print("Eighth accept lower bounds, minimum and measured holds, ms",
              *(round(n/MS, 3) for n in bounds(row, steps)))
        if late:
            failures.append((file.stem, phase, [i+1 for i in late]))
        print(phase, "ms phase, eighth connect+send, before accept, kernel lower, verified ms",
              *(round(n/MS, 3) for n in costs[-1]))
    pair.prove(points)
    pair.wake.poll.prove(waits)
    print(len(points), "paired observations,", len(waits), "polls")
    return failures


if __name__ == "__main__":
    failures = review(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE)
    for item in failures:
        print("FAIL", *item)
    sys.exit(int(bool(failures)))
