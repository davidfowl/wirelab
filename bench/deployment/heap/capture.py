"""Collect one diagnostic from a fresh public store. Keep binary files private."""
import argparse
from contextlib import contextmanager, nullcontext
import json
import os
from pathlib import Path
import signal
import subprocess
import time

from bench.scale.run import store
from bench.scale.active.run import WAVES, summarize
from ..run import SIZE, fingerprints, launch, snapshot


@contextmanager
def traffic(builds, port):
    store(port, bytes(range(3)))
    with subprocess.Popen([builds / "active", str(port), str(SIZE), str(WAVES)],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as client:
        try:
            if client.stdout.readline() != "ready\n":
                raise RuntimeError("warmup failed")
            client.stdin.write("go\n")
            client.stdin.flush()
            if client.stdout.readline() != "done\n":
                raise RuntimeError("wave failed")
            result = summarize(json.loads(client.stdout.readline()), SIZE, WAVES)
            yield result["checked"]  # Go keeps every socket open until stdin EOF.
            client.stdin.close()
            if client.wait(timeout=10):
                raise RuntimeError("client failed")
        finally:
            if client.poll() is None:
                client.kill()


@contextmanager
def tracing(proc, folder):
    log = folder / "trace.log"
    with log.open("x") as stream, subprocess.Popen([
        "dotnet-trace", "collect", "-p", str(proc.pid), "--profile", "gc-verbose",
        "--buffering-mode", "Block", "--buffersize", "16", "-o", folder / "gc.nettrace",
        "--duration", "00:00:00:45"], stdout=stream, stderr=subprocess.STDOUT,
        stdin=subprocess.DEVNULL) as tracer:
        try:
            deadline = time.monotonic() + 15
            trace = folder / "gc.nettrace"
            while not trace.exists() or not trace.stat().st_size:
                if tracer.poll() is not None or time.monotonic() > deadline:
                    raise RuntimeError("trace did not start")
                time.sleep(.05)
            yield
            if tracer.poll() is not None:
                raise RuntimeError("trace ended before client exit")
        finally:
            if tracer.poll() is None:
                tracer.send_signal(signal.SIGINT)
                if tracer.wait(timeout=30):
                    raise RuntimeError("trace failed")


def collect(builds, folder, phase, heap):
    before = fingerprints(builds)
    if phase == "cold":
        from .idle import quiet
        def first(pid):
            subprocess.run(["dotnet-gcdump", "collect", "-p", str(pid),
                            "-o", folder / "live.gcdump"], check=True, timeout=45)
        row = dict(phase=phase, **quiet(builds, "shared", first))
    else:
        row = session(builds, folder, phase, heap)
    if fingerprints(builds) != before:
        raise RuntimeError("build changed")
    (folder / "record.json").write_text(json.dumps(row) + "\n")
    print(row)


def session(builds, folder, phase, heap):
    with launch(builds, "shared") as (proc, port, pids):
        def observe():
            return snapshot(proc, pids)

        def dump():
            subprocess.run(["dotnet-gcdump", "collect", "-p", str(proc.pid),
                            "-o", folder / "live.gcdump"], check=True, timeout=45)
            row["collected_kib"] = observe()
            if heap:
                subprocess.run(["dotnet-dump", "collect", "-p", str(proc.pid), "--type", "Heap",
                                "-o", folder / "heap.dmp"], check=True, timeout=60)

        time.sleep(1)
        row = dict(phase=phase, ready_kib=observe())
        if phase == "ready":
            dump()
        else:
            with tracing(proc, folder) if phase == "trace" else nullcontext():
                with traffic(builds, port) as checked:
                    row.update(checked=checked, open_kib=observe())
                    if phase == "open":
                        dump()
                time.sleep(1)
                if phase != "open":
                    row["closed_kib"] = observe()
                if phase == "closed":
                    dump()
    return row


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("builds", type=Path)
    parser.add_argument("folder", type=Path)
    parser.add_argument("phase", choices=("cold", "ready", "open", "closed", "trace"))
    parser.add_argument("--heap", action="store_true")
    args = parser.parse_args()
    if not __debug__:
        parser.error("the store checks require assertions")
    os.umask(0o077)
    args.folder.mkdir(mode=0o700)
    collect(args.builds, args.folder, args.phase, args.heap)
