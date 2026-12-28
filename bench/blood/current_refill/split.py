"""Time the first possible handover in the existing split busy control (#303)."""
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from time import process_time_ns

from bench.library import memory, process_clock
from tests.library import busy_progress, idle_slots
from tests.server.admission.handover.run import listener
from tests.server.admission.qualification.reuse import client_counts
from .gates import INTEGRATED, require

STOCK = "e247ce5cf1cd27b70cf5744c613719857eefc9af0f26e71faf3fa95931c6b5d9"
MS = 1_000_000


def progress(trace):
    # Reuse the common validator for identity, prefix order, duration of
    # each sleep and send/reply order. The raw deadline remains unrounded.
    require(not {"failed", "error"}.intersection(trace["waiter"]), "failed waiter")
    summary, failures = busy_progress.summarize(dict(trace, split=True), slots=8)
    require(not failures and not summary["unattempted"], "incomplete workload")
    counts = client_counts(trace)
    owners = trace["clients"]
    n = idle_slots.BUSY_ROUNDS
    require(len(owners) == 8 and counts["verified"] == 8 * (n + 1), "missing replies")
    start = trace["waiter"]["start"]
    for c in owners:
        require(c.get("announced", []) in ([], [n]), "early close")
        require(c["replies"][0] <= start < c["sends"][-1], "not full during wait")
    # Each of the first 39 follow-ups commits the next request. None of
    # these eight owners can hand over before its last suffix is sent.
    first = min(owners, key=lambda c: c["sends"][-1])
    last = first["sends"][-1]
    elapsed = trace["waiter"]["received"] - start
    require(elapsed >= last - start, "reply before any final suffix")
    pauses = sum(end - begin for begin, end in first["sleep"][:-1])
    requested = (n - 1) * idle_slots.BUSY_PAUSE_MS * MS
    return dict(counts, first_suffix_ms=(last - start) / MS,
                sleep_overrun_ms=(pauses - requested) / MS,
                suffix_to_waiter_ms=(elapsed - last + start) / MS)


def trial(binary, traced, *, analyze=progress):
    trace = {"measure_reuse": True} if traced else None
    with listener(str(binary)) as (proc, port):
        require(proc.args[2:] == ["0", "8"], "use a blood directory")
        clock = process_clock(proc.pid)
        client, server = process_time_ns(), clock()
        elapsed, gap = idle_slots.busy(port, 8, split=True, trace=trace)
        server, client = clock() - server, process_time_ns() - client
        peak = memory(proc.pid, "status", "VmHWM")
    detail = analyze(trace) if traced else {}
    return dict(waiter_ms=elapsed * 1000, passed=elapsed < idle_slots.LIMIT,
                longest_pause_ms=gap, client_cpu_ms=client / MS,
                server_cpu_ms=server / MS, peak_kib=peak, **detail)


def compare(stock, integrated):
    require(__debug__ and os.sched_getaffinity(0) == {0, 1}, "use CPUs 0 and 1")
    failed = False
    arms = [(stock, STOCK), (integrated, INTEGRATED)]
    for traced in (False, True):
        for binary, digest in arms + arms[::-1]:
            require(sha256(binary.read_bytes()).hexdigest() == digest, "wrong executable")
            row = trial(binary, traced)
            require(sha256(binary.read_bytes()).hexdigest() == digest, "binary changed")
            print(json.dumps(dict(sha256=digest, traced=traced, **row)), flush=True)
            failed |= not row["passed"]
    return int(failed)


if __name__ == "__main__":
    sys.exit(compare(*(Path(arg).resolve() for arg in sys.argv[1:])))
