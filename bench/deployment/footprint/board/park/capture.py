"""Measure server CPU up to the pending first read on two socket paths."""
from contextlib import contextmanager
import argparse
from functools import partial
import json
import os
from pathlib import Path
import re
import resource
import time
from unittest.mock import patch

from ..nginx import capture as shared
from ..nginx.capture import PEERS, WAVES, base, difference, pace, require, run
from .orders import ARMS

HERE = Path(__file__).parent
LIB = "33edf563eaa647010cae5f56cd21d42602c892ff59f9fb23f78e2b8558607926"
APP = "41758f34ada89cd2d9ada327ee9151a1b53ec5cc32da452e7d3c0aabb039475d"
STEPS = ("accepted", "empty", "admitted", "opened", "parked")


def schedule(reverse=False):
    # Every arm occurs in every position and follows every other arm once.
    for batch in (reversed(range(4)) if reverse else range(4)):
        for i in ((2, 3, 1, 0) if reverse else (0, 1, 3, 2)):
            yield batch + 1, ARMS[(i + batch) % 4]


def validate(pins, probe=False, *, builds=ARMS):
    require(not probe and builds == ARMS and set(pins) == {"Http11.dll", "Apps.dll", "client", "board"}
            and pins["Apps.dll"] == APP and pins["Http11.dll"] == LIB
            and len(set(pins.values())) == 4 and all(re.fullmatch("[0-9a-f]{64}", v)
                                                    for v in pins.values()), "diagnostic builds")


def artifacts(root):
    folder = root / "stock-ordinary"
    pins = {name: base.digest(folder / name) for name in ("Http11.dll", "Apps.dll")}
    pins.update(client=base.digest(root / "client"), board=base.digest(folder / "app/Apps"))
    validate(pins)
    return pins


def key(arm, probe):
    require(arm in ARMS and not probe, "unexpected transport")
    return "board"


@contextmanager
def application(root, arm):
    app = root / "stock-ordinary/app/Apps"
    command = [app, str(base.PORT), "1024", arm.removesuffix("Steps")]
    with base.port_lock(base.PORT), base.run.child(command) as proc:
        base.run.ready(proc)
        proc.steps = arm.endswith("Steps")
        yield proc, base.identity(proc.pid)


def send(proc, command):
    proc.stdin.write(command + "\n")
    proc.stdin.flush()


def observe(proc, expected, count):
    label, n, allocated, gen0, gen1, gen2 = base.run.line(proc).split()
    require(label == expected and int(n) == count, "incomplete stage")
    return [int(n), int(allocated), int(gen0), int(gen1), int(gen2)]


def cycle(root, proc, ids, sample, readings):
    command = pace.command(["env", f"WIRELAB_SENDERS={PEERS}", root / "client",
                            str(base.PORT), str(PEERS), str(WAVES), "4"])
    mode = "steps" if proc.steps else "plain"
    send(proc, f"arm {PEERS} {mode}")
    counters = [observe(proc, "armed", 2)[1:]]
    spans, marks = {}, []
    clocks = readings()
    with base.run.child(command) as driver:
        connected, elapsed = base.run.line(driver).split()
        require(connected == "connected" and int(elapsed) > 0, "dial barrier")
        marks.append(["dialed", PEERS])
        for step in STEPS if proc.steps else STEPS[-1:]:
            count, *stats = observe(proc, step, PEERS)
            clocks.extend(readings())
            marks.append([step, count])
            counters.append(stats)
            if step != "parked":
                send(proc, step)
        spans["setup"] = [clocks[:1], clocks[-1:]]
        pace.check_affinity(ids, driver.pid, root / "client")
        result = dict(connected=sample(), dial_ns=int(elapsed), admission_ns=clocks,
                      counters=counters, marks=marks)
        client = base.process_clock(driver.pid)

        def exchange(phase, request, reply):
            before = readings()
            send(driver, request)
            require(base.run.line(driver) == reply, phase)
            spans[phase] = [before, readings()]

        marks.append(["warm", result["connected"]["peers"]])
        exchange("first", "warm", "ready")
        pace.check_affinity(ids, driver.pid, root / "client")
        result["warm"] = sample()
        marks.append(["checked", result["warm"]["peers"]])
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
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--reverse", action="store_true")
    args = parser.parse_args()
    os.umask(0o077)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    with (patch.object(shared, "artifacts", artifacts), patch.object(shared, "schedule", partial(schedule, args.reverse)),
          patch.object(shared, "application", application), patch.object(run, "key", key)):
        shared.capture(args.root.resolve(), cycle)
