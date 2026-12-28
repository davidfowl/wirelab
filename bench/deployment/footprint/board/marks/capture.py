"""Pair the two ends of one paced group without synchronizing wall clocks."""
from contextlib import contextmanager
from itertools import permutations
import json
import os
from pathlib import Path
import resource
import sys
from unittest.mock import patch

from .. import capture as board
from ..cpus.capture import ARMS, PEERS, SERVER, WAVES, base, native, pace, placement, quota, require, retained, run

HERE = Path(__file__).parent
LIBRARY = "3d758cec1a9b5e6b5690a6a27634cdbb39b25a43ba7176688e723643f9336816"
HOSTS = {
    ("stock", "ordinary"): "350ec826631241015dc30d65fbe6c7098f17603475ffd2a06c5072c8670f1857",
    ("cached", "ordinary"): "f9c3b872310ef525dad244d16b58f00919a4bd19b89b848a018493983c89c141",
}


@contextmanager
def diagnostic():
    with (placement("wide"), patch.object(run, "GROUPS", 1),
          patch.object(board, "HOSTS", HOSTS), patch.object(board, "LIBRARY", LIBRARY)):
        yield


def schedule():
    for batch, order in enumerate(permutations(ARMS), 1):
        for arm in order:
            yield batch, arm, PEERS


def join(trace, recordings):
    # Keep the client column order. Discard port numbers before archiving.
    ports = trace["ports"]
    require(len(ports) == len(set(ports)) == PEERS and
            all(type(p) is int and 0 < p <= 65535 for p in ports), "client identity")
    by_port = {}
    for port, *marks in recordings:
        require(port not in by_port and len(marks) == 4 * (WAVES + 2)
                and marks[0] > 0 and marks == sorted(marks), "server sequence")
        by_port[port] = marks
    require(set(ports) == by_port.keys(), "different sockets")
    # First and last requests are warmup and reuse. No pipelining or redials.
    return [[[*client, *by_port[port][4*i:4*i+4]]
             for port, client in zip(ports, group, strict=True)]
            for i, group in enumerate(trace["waves"], 1)]


def bounds(group):
    # A client may check the response before the server resumes from
    # its send. Only the stamp BEFORE the send gives a lower bound.
    lower = max(write - checked for _, _, checked, _, _, write, _ in group)
    upper = min(first - start for start, _, _, first, _, _, _ in group)
    require(lower <= upper, "inconsistent clock constraints")
    return lower, upper


def compact(groups):
    # Per-wave extrema preserve the full offset intersection. Store each
    # waiting GET relative to its original deadline, in integer nanoseconds.
    spans = [bounds(g) for g in groups]
    origin = max(lo for lo, _ in spans)
    require(origin <= min(hi for _, hi in spans), "no common clock offset")
    records = []
    for wave, group in enumerate(groups, 1):
        due = wave * pace.clocks.INTERVAL_NS
        waiting = [[a - due, b - due, c - due, *(t - origin - due for t in marks)]
                   for a, b, c, *marks in group if b <= due < c]
        records.append(waiting)
    return dict(offsets=[[lo-origin, hi-origin] for lo, hi in spans], waiting=records)


def cycle(root, proc, ids, sample, lanes, last, probe):
    proc.stdin.write(f"arm {PEERS} {WAVES + 2}\n")
    proc.stdin.flush()
    require(base.run.line(proc) == f"armed {len(SERVER)}", "recorder startup")
    trace = {}

    def summarize(data, size, waves):
        trace.update(data)
        return run.deadlines(data, size, waves, lanes=lanes)

    with patch.object(pace.clocks, "summarize", summarize):
        result = native.cycle(root, proc, ids, sample, lanes, last, probe)
    proc.stdin.write("dump\n")
    proc.stdin.flush()
    rows = [list(map(int, proc.stdout.readline().split())) for _ in range(PEERS)]
    require(proc.stdout.readline().strip() == "done", "incomplete dump")
    result.update(compact(join(trace, rows)))
    return result


def capture(root):
    require(__debug__ and os.sched_getaffinity(0) == SERVER
            and os.getenv("DOTNET_PROCESSOR_COUNT") == "2", "server processors")
    require(not any(k.upper().startswith(("DOTNET_GC", "COMPLUS_", "MALLOC_", "LD_PRELOAD",
                                         "DOTNET_EVENTPIPE")) for k in os.environ), "runtime overrides")
    with (diagnostic(), patch.object(base, "store", board.seed), patch.object(retained, "cycle", cycle),
          patch.object(pace.clocks, "WAVES", WAVES), (root / "marks.jsonl").open("x") as log):
        pins = board.artifacts(root)
        print(json.dumps(pins), file=log, flush=True)
        for batch, arm, lanes in schedule():
            print(batch, arm, flush=True)
            row = dict(batch=batch, arm=arm)
            try:
                quota()
                row.update(run.measure(root, arm, False, pins, lanes))
                quota()
            except Exception as error:
                print(json.dumps(dict(row, failed=type(error).__name__)), file=log, flush=True)
                raise
            print(json.dumps(row, separators=(",", ":")), file=log, flush=True)
        require(board.artifacts(root) == pins, "executable changed")


if __name__ == "__main__":
    os.umask(0o077)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    capture(Path(sys.argv[1]).resolve())
