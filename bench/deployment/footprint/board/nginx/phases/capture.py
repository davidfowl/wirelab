"""Pause on a full set of accepted sockets before any peer sends its first GET."""
import json
import os
from pathlib import Path
import resource
import sys
import time

from ..capture import PEERS, WAVES, base, capture, difference, pace, require

HERE = Path(__file__).parent
PHASES = ("setup", "first", "timed", "reuse", "close")


def accepted(ids):
    # A TCP handshake can finish before accept. Require the server's own
    # descriptor table to include all clients before authorizing writes.
    deadline = time.monotonic() + 5
    while sum(base.run.sample(pid, base.PORT)["established"] for pid in ids) != PEERS:
        require(time.monotonic() < deadline, "incomplete acceptance")
        time.sleep(.01)


def cycle(root, proc, ids, sample, readings):
    command = pace.command(["env", f"WIRELAB_SENDERS={PEERS}", root / "client",
                            str(base.PORT), str(PEERS), str(WAVES), "4"])
    spans = {}
    setup = readings()
    with base.run.child(command) as driver:
        require(base.run.line(driver) == "connected", "dial barrier")
        accepted(ids)
        spans["setup"] = [setup, readings()]
        pace.check_affinity(ids, driver.pid, root / "client")
        result = dict(connected=sample())
        client = base.process_clock(driver.pid)

        def exchange(phase, request, reply):
            before = readings()
            driver.stdin.write(request + "\n")
            driver.stdin.flush()
            require(base.run.line(driver) == reply, phase)
            spans[phase] = [before, readings()]

        exchange("first", "warm", "ready")
        pace.check_affinity(ids, driver.pid, root / "client")
        result["warm"] = sample()
        driver_start = client()
        exchange("timed", "go", "done")
        result["client_cpu_ns"] = client() - driver_start
        pace.check_affinity(ids, driver.pid, root / "client")
        result["end"] = sample()
        trace = json.loads(driver.stdout.readline())
        exchange("reuse", "reuse", "reused")
        pace.check_affinity(ids, driver.pid, root / "client")
        result["reused"] = sample()
        result["final_checked"] = result["reused"]["peers"]
        then, closing = time.monotonic_ns(), readings()
        driver.stdin.close()
        require(driver.wait(timeout=25) == 0, "driver exit")
        result["drained"] = sample(empty=True)
        spans["close"] = [closing, readings()]
        result["close_wall_ns"] = time.monotonic_ns() - then
        require(proc.poll() is None and base.identity(proc.pid) == ids, "process identity")
    timed = difference(*reversed(spans["timed"]))
    close = difference(*reversed(spans["close"]))
    result.update(spans=spans, process_cpu_ns=timed, cpu_ns=sum(timed),
                  process_close_ns=close, close_cpu_ns=sum(close))
    result.update(base.active.summarize(trace, PEERS, WAVES))
    result.update(pace.clocks.summarize(trace, PEERS, WAVES))
    pace.clocks.check(result)
    return result


if __name__ == "__main__":
    os.umask(0o077)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    capture(Path(sys.argv[1]).resolve(), cycle)
