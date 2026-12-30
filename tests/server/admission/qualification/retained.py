"""One whole-GET busy workload per native example in the verified candidate ZIPs."""
import argparse
from collections import Counter
from contextlib import chdir
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from time import process_time_ns

from bench.library import memory, process_clock
from evidence.server_build import check, download
from tests.interop import server
from tests.library import busy_progress as busy, idle_slots
from . import reuse


def summarize(trace, slots):
    """Attribute the closing reply to the old connection, even on the final GET."""
    if trace["split"] or not trace.get("measure_reuse"):
        raise ValueError("expected whole requests with reconnect observations")
    counts, failures = busy.summarize(trace, slots=slots)
    if failures or counts["waiter_ms"] is None:
        raise ValueError("missing a reply")
    waiter = trace["waiter"]
    clients = trace["clients"]
    original = {c["port"] for c in clients}
    spans = list(reuse.requests(trace))
    replies = Counter(port for port, *_ in spans)
    before = {port for port, _, end, _ in spans if end < waiter["start"]}
    after = {port for port, _, end, _ in spans if end > waiter["start"]}
    first = sum(replies[port] for port in original)
    counts.update(
        overlap=sum(c["replies"][0] <= waiter["start"] < c["sends"][-1] for c in clients),
        original_overlap=len(original & before & after),
        verify_ms=busy.distribution([end - start for _, start, end, _ in spans]),
        waiter_ns=waiter["received"] - waiter["start"],
        under_second=waiter["received"] - waiter["start"] < int(idle_slots.LIMIT * 1_000_000_000),
        original_replies=first,
        replacement_replies=counts["replies"] - first,
        original_complete=sum(replies[port] == busy.ROUNDS + 1 for port in original),
        reconnects=sum(len(c.get("reconnected", [])) for c in clients),
        # One-based reply numbers. The initial GET has index zero in the trace.
        closing_replies={i: [n + 1 for n in c["announced"]]
                         for i, c in enumerate(clients) if c.get("announced")},
    )
    return counts


def capture(name, row):
    command, port = idle_slots.EXAMPLES[name]
    slots = idle_slots.SLOTS[name]
    row.update(slots=slots, expected=slots * (busy.ROUNDS + 1))
    trace = dict(split=False, measure_reuse=True)
    with server(command + [str(port), *idle_slots.FULL.get(name, [])], port) as proc:
        clock = process_clock(proc.pid)
        cpu, driver = clock(), process_time_ns()
        try:
            idle_slots.busy(port, slots, trace=trace)
        finally:
            clients = trace.get("clients", [])
            attempted = sum(len(c["sends"]) for c in clients)
            checked = sum(len(c["replies"]) for c in clients)
            row.update(replies=checked, failed=attempted - checked, unattempted=row["expected"] - attempted,
                       waiter_received="received" in trace.get("waiter", {}))
            if "first" in trace:
                row["first_failure"] = {k: trace["first"][k] for k in ("index", "number")}
            row.update(server_cpu_ns=clock() - cpu, driver_cpu_ns=process_time_ns() - driver,
                       peak_kib=memory(proc.pid, "status", "VmHWM"))
    row.update(summarize(trace, slots))
    row["progress"] = row["overlap"] == slots
    if not row["progress"] or row["original_overlap"] != slots or not row["under_second"]:
        raise ValueError("incomplete overlap or missed admission target")


def run(archives, revision, output):
    if not __debug__ or any(key in os.environ for key in ("BLOOD_EXAMPLE", "RATTLE_EXAMPLE")):
        raise ValueError("require assertions and the archived examples")
    harness = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=check.ROOT, text=True).strip()
    passed = True
    with output.open("x") as stream:
        for language in check.NAMES:
            name = "csharp" if language == "dotnet" else language
            row = dict(revision=revision, harness=harness, server=name, passed=False,
                       cpus=sorted(os.sched_getaffinity(0)))
            try:
                with TemporaryDirectory() as folder:
                    root = Path(folder).resolve()
                    digest = (archives / f"{language}.sha256").read_text().strip()
                    record = download.verify(archives / f"{language}.zip", language, revision, digest, stage=root)
                    row["archive"] = digest
                    with chdir(root):
                        capture(name, row)
                    if check.outputs(root, language, revision) != record["files"]:
                        raise ValueError("example files changed")
                row["passed"] = True
            except Exception as error:
                row["failure"] = type(error).__name__
                passed = False
            print(json.dumps(row), file=stream, flush=True)
            print(name, "passed" if row["passed"] else "failed", flush=True)
    return passed


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archives", type=Path, required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    raise SystemExit(0 if run(args.archives, args.revision, args.output) else 1)
