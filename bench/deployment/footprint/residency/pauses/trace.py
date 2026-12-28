"""Trace only a disposable diagnostic listener. Never store raw events in git."""
from contextlib import contextmanager
import json
import signal
import subprocess
import time


@contextmanager
def record(proc, folder):
    trace = folder / "runtime.nettrace"
    command = ["taskset", "-c", "0-3", "dotnet-trace", "collect", "-p", str(proc.pid),
               "--providers", "Microsoft-Windows-DotNETRuntime:0x1:4", "--rundown", "false",
               "--buffering-mode", "Block", "--buffersize", "16", "--duration", "00:00:00:45",
               "-o", trace]
    with (folder / "collector.log").open("x") as log, subprocess.Popen(
            command, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT) as tracer:
        try:
            deadline = time.monotonic() + 15
            while not trace.exists():
                if tracer.poll() is not None or time.monotonic() > deadline:
                    raise RuntimeError("trace did not start")
                time.sleep(.05)
            time.sleep(.3)
            yield trace
            if tracer.poll() is not None:
                raise RuntimeError("trace ended early")
        finally:
            if tracer.poll() is None:
                tracer.send_signal(signal.SIGINT)
                if tracer.wait(timeout=30):
                    raise RuntimeError("trace failed")


def read(reader, trace):
    return json.loads(subprocess.check_output(["dotnet", reader, trace], text=True, timeout=30))
