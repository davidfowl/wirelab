"""Pair the original 128-client workload with one event loop on Linux (#155)."""
import argparse
import json
import os
from pathlib import Path
import platform
import tempfile
import time

from tests.library import busy_progress as progress, idle_slots
from tests.server.admission.busy_gap.report import trial
from tests.server.admission.busy_gap.run import digest
from tests.server.admission.drivers import event_loop
from tests.server.admission.metrics import monitor


def schedule():
    # Balance driver order within each write schedule and alternate which
    # write schedule goes first. Each observation starts a new server.
    for pair in range(1, 5):
        for case in (("ordinary", "active") if pair % 2 else ("active", "ordinary")):
            drivers = ("threads", "loop")
            for driver in drivers if pair in (1, 4) else reversed(drivers):
                yield f"{pair}-{case}-{driver}", case, driver


def throttle_count():
    # Shared counter. A change here cannot identify a particular delayed task.
    stats = Path("/sys/fs/cgroup/cpu.stat")
    if stats.exists():
        for line in stats.read_text().splitlines():
            key, value = line.split()
            if key == "nr_throttled":
                return int(value)
    return None


def measure(driver):
    busy = idle_slots.busy if driver == "threads" else event_loop.busy

    def run(port, slots, *, trace, split):
        trace["driver"] = busy.__module__
        before = throttle_count()
        start = time.process_time_ns()
        try:
            return busy(port, slots, trace=trace, split=split)
        finally:
            trace["client_cpu_ns"] = time.process_time_ns() - start
            trace["throttles"] = None if before is None else throttle_count() - before
    return run


def capture(root, client, server):
    original = os.sched_getaffinity(0)
    if client == server or not {client, server} <= original:
        raise ValueError("choose distinct client and server CPUs from the affinity mask")
    root.mkdir(parents=True)
    with tempfile.TemporaryDirectory() as tmp:
        hook = monitor.build(Path(tmp))
        app = Path(progress.COMMAND[1])
        files = [app, app.with_name("Http11.dll"), hook]
        builds = {f.name: digest(f) for f in files}
        settings = dict(client=client, other=server, python=platform.python_version(), builds=builds)
        (root / "builds.json").write_text(json.dumps(settings, indent=2) + "\n")
        try:
            os.sched_setaffinity(0, {client})
            for name, case, driver in schedule():
                print("Capturing", name, flush=True)
                folder = root / name
                progress.workload(folder, split=progress.CASES[case][0], hook=hook,
                                  server_cpu=server, driver=measure(driver))
                trace = json.loads((folder / "clients.json").read_text())
                (folder / "client.cpu").write_text(str(trace["client_cpu_ns"]) + "\n")
                if builds != {f.name: digest(f) for f in files}:
                    raise RuntimeError("build changed during the comparison")
        finally:
            os.sched_setaffinity(0, original)


def long_pauses(clients, waiter):
    """Client-visible overlap only. The waiter may already have been accepted."""
    start, end = waiter["start"], waiter["received"]
    threshold = idle_slots.IDLE_MS * progress.MS
    counts = dict(before=0, after=0, partial=0, at_least_100ms=0)
    for peer in clients:
        # Exclude setup and the final sleep, as in busy_progress.summarize.
        for a, b in zip(peer["replies"][1:], peer["sends"][2:]):
            if b - a < threshold:
                continue
            if b <= start:
                counts["before"] += 1
            elif a >= end:
                counts["after"] += 1
            elif min(b, end) - max(a, start) >= threshold:
                counts["at_least_100ms"] += 1
            else:
                counts["partial"] += 1
    return counts


def timing(trace):
    # The first follow-up is unslept. Submitting 128 jobs may delay the
    # waiter differently from creating 128 tasks on a single event loop.
    clients = trace["clients"]
    waiter = trace["waiter"]["start"]
    initial = max(p["replies"][0] for p in clients)
    first = [p["sends"][1] for p in clients]
    if min(first) < initial or waiter < initial + 200 * progress.MS:
        raise ValueError("workload started out of order")
    return dict(waiter_offset_ns=waiter - initial, launch_spread_ns=max(first) - min(first),
                started_by_waiter=sum(t <= waiter for t in first),
                attempts_by_waiter=sum(t <= waiter for p in clients for t in p["sends"][1:]))


def replay(root):
    settings = json.loads((root / "builds.json").read_text())
    if settings["client"] == settings["other"]:
        raise ValueError("expected separate CPUs")
    missed = []
    for name, case, driver in schedule():
        folder = root / name
        trace = json.loads((folder / "clients.json").read_text())
        expected = idle_slots if driver == "threads" else event_loop
        if trace["driver"] != expected.__name__:
            raise ValueError("wrong driver")
        result = trial(folder, settings, "apart", case)
        if result["client_cpu_ns"] != trace["client_cpu_ns"]:
            raise ValueError("client CPU mismatch")
        if result["waiter_error"] is not None:
            # trial returns early on a waiter error. Retain counters anyway.
            progress.check_window(trace)
            result["server"] = trace["metrics"]
        else:
            counts = long_pauses(trace["clients"], trace["waiter"])
            if sum(counts.values()) != result["pauses_at_least_100ms"]:
                raise ValueError("inconsistent pause count")
            result["overlap"] = counts
        result.update(timing(trace), throttles=trace["throttles"])
        print(json.dumps(dict(name=name, **result)), flush=True)
        if result["failed"] or result["waiter_error"] is not None or "exception" in result or "inconclusive" in result:
            missed.append(name)
    if missed:
        raise SystemExit("Failures or incomplete observations retained in " + ", ".join(missed))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--keep", type=Path)
    mode.add_argument("--replay", type=Path)
    parser.add_argument("--cpus", type=int, nargs=2, metavar=("CLIENT", "SERVER"))
    args = parser.parse_args()
    if not __debug__ or bool(args.keep) != bool(args.cpus):
        parser.error("enable assertions and specify --cpus only with --keep")
    if args.keep:
        capture(args.keep, *args.cpus)
    replay(args.keep or args.replay)
