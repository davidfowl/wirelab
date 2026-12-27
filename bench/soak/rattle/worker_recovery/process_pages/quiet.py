"""Recover the possible /free poll count for fixed-count workloads from rchar."""
from pathlib import Path
import subprocess

from bench.soak import run
from bench.soak.rattle.retention.fixed import SLOTS
from ..cold_get.replay import wire
from ..report import require

PROBE = wire(None, ["/free"])


def active(work):
    if work == "tiny":
        return wire("tiny", [])
    require(work in ("fixed", "partial"), "unknown wire plan")

    def get(target):
        return len(b"GET %s HTTP/1.1\r\nHost: a\r\n\r\n" % target)

    post = b"POST /sum HTTP/1.1\r\nHost: a\r\nExpect: 100-continue\r\n"
    refusal = len(post + b"Content-Length: 1\r\n\r\n")
    fixed = len(post + b"Content-Length: %d\r\n\r\n" % run.LARGEST) + run.LARGEST
    echoes = sum(get(b"/echo?%d" % i) for i in range(run.STEADY))
    if work == "fixed":
        return (get(b"/free") + SLOTS * (refusal + fixed)
                + echoes + run.STEADY * get(b"/bytes/1000000"))
    # Partial.finish_upload follows a one-byte chunk by the entire remainder.
    chunk = len(post + b"Transfer-Encoding: chunked\r\n\r\n1\r\nx\r\n"
                + b"%x\r\n\r\n0\r\n\r\n" % (run.LARGEST - 1)) + run.LARGEST - 1
    return (3 * get(b"/free") + SLOTS * refusal + SLOTS // 2 * (fixed + chunk)
            + echoes + sum(get(b"/echo?%d-2" % i) for i in range(run.STEADY))
            + sum(get(b"/echo?done-%d" % i) for i in range(SLOTS)))


def points(cuts):
    before = 0
    for cut in cuts:
        work = cut["work"]
        if work == "mixed":
            continue
        now = sum(task[0] for task in cut["tasks"])
        # Subtract the successful readiness query on each new process.
        extra = PROBE if cut["period"] == 0 else before
        yield now - extra, active(work) + wire(None, ["/settle"]), PROBE
        before = now


def polls(received, planned, width):
    count, remainder = divmod(received - planned, width)
    require(remainder == 0 and count > 0, "unaccounted request bytes")
    return count


def prove(orders):
    data = [point for _, _, cuts in orders for point in points(cuts)]
    counts = [polls(*point) for point in data]
    output = subprocess.check_output(
        ["lean", "-DwarningAsError=true", "--run", Path(__file__).with_name("Quiet.lean"),
         *(",".join(map(str, point)) for point in data)], text=True, timeout=90)
    require([tuple(map(int, line.split())) for line in output.splitlines()] ==
            [(n, 300 * n, n - 1) for n in counts], "poll bounds")
    print(len(counts), "fixed-count periods, inferred poll count range", min(counts), max(counts))
