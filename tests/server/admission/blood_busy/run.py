"""Paired eight-worker Blood runs. Preserve complete traces even on a lost GET."""
import argparse
from datetime import datetime, timezone
import gzip
import hashlib
import json
import os
from pathlib import Path
import platform
import resource
import socket
import subprocess
import tempfile
import time

from tests.interop import port_lock
from tests.library import idle_slots
from tests.server.admission.blood_timing import live, probe

SLOTS = idle_slots.SLOTS["blood"]
HOLD_MS = 450


def schedule():
    cases = [(apart, split, logged) for apart in (True, False)
             for split in (False, True) for logged in (False, True)]
    for repeat, block in enumerate((cases, reversed(cases)), 1):
        for apart, split, logged in block:
            yield dict(repeat=repeat, apart=apart, split=split, logged=logged, hold_ms=0)
    for split in (False, True):
        yield dict(repeat=0, apart=True, split=split, logged=True, hold_ms=HOLD_MS)


def hold_first():
    # Only the two controls pause before follow-up 1. At this point all
    # initial replies have been verified. The normal waiter starts at 200 ms.
    held = set()

    def pause(peer):
        port = peer.getsockname()[1]
        if port in held:
            return None
        held.add(port)
        before = time.monotonic_ns()
        time.sleep(HOLD_MS / 1000)
        return [before, time.monotonic_ns()]

    return pause


def cpu_us():
    # One listener and no other children between the two samples.
    usage = resource.getrusage(resource.RUSAGE_CHILDREN)
    return round((usage.ru_utime + usage.ru_stime) * 1e6)


def launch(app, cpu, trace, path, driver=idle_slots.busy):
    command = ["taskset", "-c", str(cpu), app, str(live.PORT)]
    with port_lock(live.PORT), path.open("xb") as log:
        before = cpu_us()
        with subprocess.Popen(command, stdout=log) as proc:
            try:
                for _ in range(150):
                    if proc.poll() is not None:
                        raise RuntimeError("listener exited")
                    try:
                        with socket.create_connection(live.ADDRESS, 2) as peer:
                            trace["ready"] = peer.getsockname()[1]
                        break
                    except ConnectionRefusedError:
                        time.sleep(.02)
                else:
                    raise TimeoutError("listener startup")
                if trace["logged"]:
                    live.settled(path)
                if os.sched_getaffinity(proc.pid) != {cpu}:
                    raise RuntimeError("unexpected server affinity")
                trace["server_cpu"] = cpu
                trace["client_cpu"] = list(os.sched_getaffinity(0))
                start = time.process_time_ns()
                trace["start_ns"] = time.monotonic_ns()
                try:
                    driver(live.PORT, SLOTS, trace=trace, split=trace["split"],
                           before_send=hold_first() if trace["hold_ms"] else None)
                except (AssertionError, OSError) as error:
                    if "first" not in trace and "error" not in trace.get("waiter", {}):
                        raise
                    trace["exception"] = repr(error)
                trace["end_ns"] = time.monotonic_ns()
                trace["client_cpu_ns"] = time.process_time_ns() - start
                if trace["logged"]:
                    live.settled(path)
                status = Path(f"/proc/{proc.pid}/status").read_text().splitlines()
                [rss] = [int(line.split()[1]) for line in status if line.startswith("VmHWM:")]
                trace["peak_kib"] = rss
            finally:
                proc.terminate()
                try:
                    proc.wait(5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    raise
        trace["server_cpu_us"] = cpu_us() - before
    trace["events"] = path.read_text().splitlines()


def capture(output, cpus, revision, *, cases=schedule, driver=idle_slots.busy):
    client, other = cpus
    original = os.sched_getaffinity(0)
    if client == other or not {client, other} <= original:
        raise ValueError("choose two CPUs in the current affinity mask")
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        ordinary = probe.ROOT / "examples/blood/hello"
        observed = probe.build(work / "logged", "hello")
        builds = {name: hashlib.sha256(path.read_bytes()).hexdigest()
                  for name, path in (("ordinary", ordinary), ("logged", observed))}
        header = dict(revision=revision, builds=builds, cpus=cpus, python=platform.python_version(),
                      kernel=platform.release(), started=datetime.now(timezone.utc).isoformat(),
                      quota=Path("/sys/fs/cgroup/cpu.max").read_text().strip(),
                      slots=SLOTS, rounds=idle_slots.BUSY_ROUNDS, pause_ms=idle_slots.BUSY_PAUSE_MS)
        with gzip.open(output, "xt") as out:
            print(json.dumps(header), file=out, flush=True)
            try:
                os.sched_setaffinity(0, {client})
                for i, trace in enumerate(cases(), 1):
                    print(i, trace, flush=True)
                    app = observed if trace["logged"] else ordinary
                    try:
                        launch(app, other if trace["apart"] else client, trace, work / str(i), driver)
                    except BaseException as error:
                        trace["aborted"] = repr(error)
                        raise
                    finally:
                        print(json.dumps(trace, separators=(",", ":")), file=out, flush=True)
                    if "exception" in trace:
                        print(i, trace["exception"], flush=True)
            finally:
                os.sched_setaffinity(0, original)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="new .jsonl.gz capture")
    parser.add_argument("--cpus", required=True, type=int, nargs=2)
    parser.add_argument("--revision", required=True, help="tested checkout commit")
    args = parser.parse_args()
    if not __debug__:
        parser.error("enable assertions")
    capture(args.output, args.cpus, args.revision)
