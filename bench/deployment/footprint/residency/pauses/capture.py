"""Bracket the Go clock on Linux and keep aggregate EventPipe timestamps only."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import os
import resource
import sys
import time

from ..limit import run as limit
from ..run import baseline, driver, turnover
from . import trace

PEERS, WAVES = driver.PEERS, driver.WAVES
clock = time.monotonic_ns


def schedule():
    for batch in range(1, 7):
        for arm in (("stock", "limit") if batch % 2 else ("limit", "stock")):
            yield batch, arm


FILES = ("build/client", "build/stock/jit/Http11.dll", "build/stock/Probe",
         "reader/Reader.dll", "reader/Microsoft.Diagnostics.Tracing.TraceEvent.dll")


def artifacts(root):
    return {k: baseline.digest(root / k) for k in FILES}


def traffic(root, proc, ids):
    paced = driver.paced
    command = paced.command(["env", f"WIRELAB_SENDERS={PEERS}", root / "client",
                             str(baseline.PORT), str(PEERS), str(WAVES), "4"])
    with baseline.run.child(command) as client:
        if baseline.run.line(client) != "ready":
            raise ValueError("warmup")
        paced.check_affinity(ids, client.pid, root / "client")
        server_cpu = baseline.process_clock(proc.pid)
        client_cpu = baseline.process_clock(client.pid)
        warm = baseline.connected(ids)
        before = clock()
        counts = baseline.run.counters(proc, "sample")["collections"]
        ready = clock()
        resources = paced.throttling()
        server, sender = server_cpu(), client_cpu()
        # Go chooses origin only after reading go. It reports the final
        # wall duration before emitting done. No wall clock conversion.
        go = clock()
        client.stdin.write("go\n")
        client.stdin.flush()
        done = baseline.run.line(client)
        end = clock()
        server, sender = server_cpu() - server, client_cpu() - sender
        delta = paced.throttling()
        delta.subtract(resources)
        if done != "done":
            raise ValueError("missing replies")
        sample = clock()
        after = baseline.run.counters(proc, "sample")["collections"]
        sampled = clock()
        connected = baseline.connected(ids)
        paced.check_affinity(ids, client.pid, root / "client")
        raw = json.loads(client.stdout.readline())
        client.stdin.close()
        if client.wait(timeout=25) or proc.poll() is not None or baseline.identity(proc.pid) != ids:
            raise ValueError("final sweep or process identity")
    row = dict(warm=warm, end=connected, final=PEERS, empty=driver.drained(ids),
               counts=[counts, after], sample_times=[before, ready, go, end, sample, sampled],
               cpu_ns=server, client_cpu_ns=sender)
    row.update(baseline.active.summarize(raw, PEERS, WAVES))
    row.update(paced.summarize(raw, PEERS, WAVES, delta))
    return row, raw


def launch(root, arm, pins):
    build = root / "build"
    with TemporaryDirectory() as work, limit.host(build / arm, "stock", True) as (proc, settings):
        ids = baseline.identity(proc.pid)
        if len(ids) != 1 or baseline.digest(Path(f"/proc/{proc.pid}/exe")) != pins["build/stock/Probe"]:
            raise ValueError("server identity")
        turnover.repeated.seed(baseline.PORT, bytes(range(3)))
        with trace.record(proc, Path(work)) as path:
            row, _ = traffic(build, proc, ids)
            # Positive clock control only after the final drain. Never
            # induce collections during the traffic or before the warmup.
            left = clock()
            baseline.run.counters(proc, "collect")
            right = clock()
        events = trace.read(root / "reader/Reader.dll", path)
    # Save only relative nanoseconds. Keep warmup and calibration events
    # so a replay can check both ends of the measurement interval.
    origin = row["sample_times"][0]
    row["sample_times"] = [t - origin for t in row["sample_times"]]
    for pair in events["intervals"]:
        pair[0] -= origin
        pair[1] -= origin
    for start in events["starts"]:
        start[0] -= origin
    row.update(config=settings, calibration=[left - origin, right - origin], events=events)
    return row


def capture(root, output):
    if not __debug__ or os.sched_getaffinity(0) != driver.paced.SERVER:
        raise ValueError("reserve CPUs 0-3 for the server and tracer and 4 for the client")
    if os.getenv("DOTNET_PROCESSOR_COUNT") != "4" or any(
            s.upper().startswith(("DOTNET_GC", "COMPLUS_GC", "DOTNET_EVENTPIPE")) for s in os.environ):
        raise ValueError("expected four processors and no GC or tracing overrides")
    pins = artifacts(root)
    with output.open("x") as log:
        print(json.dumps(pins), file=log, flush=True)
        for batch, arm in schedule():
            print(batch, arm, flush=True)
            row = launch(root, arm, pins)
            print(json.dumps(dict(row, batch=batch, arm=arm), separators=(",", ":")), file=log, flush=True)
    if pins != artifacts(root):
        raise ValueError("artifacts changed")


if __name__ == "__main__":
    os.umask(0o077)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    capture(Path(sys.argv[1]).resolve(), Path(sys.argv[2]))
