"""Run installed origin units on private loopback and validate systemd drains."""
import asyncio
from contextlib import asynccontextmanager
import json
import os
from pathlib import Path
import select
import socket
import subprocess
import sys
from time import monotonic, sleep

from bench.rollout.receipts.edge.account import TIMEOUT
from bench.rollout.receipts.replay import require
from bench.soak.origin import outcomes
from . import live, receipt

CLOSED = b"service: stdin closed\n"


def state(unit):
    properties = "ActiveState,SubState,Result,MainPID,ExecMainStatus,ControlGroup,NRestarts"
    output = subprocess.check_output(
        ["systemctl", "show", unit, "--property=" + properties], text=True, timeout=3)
    return dict(line.split("=", 1) for line in output.splitlines())


def request(action, unit):
    subprocess.run(["systemctl", "--no-block", action, unit], check=True, timeout=3)


def wait_for(check, reason):
    deadline = monotonic() + TIMEOUT
    while not check():
        if monotonic() >= deadline:
            raise TimeoutError(reason)
        sleep(.005)


class Instance:
    def __init__(self, port, totals):
        self.port = port
        self.unit = f"wirelab-origin@{port}.service"
        log = Path("/run/wirelab-test") / str(port)
        self.out, self.err = log.with_suffix(".out"), log.with_suffix(".err")
        self.returncode = None
        self.totals = totals

    def poll(self):
        # A pidfd indicates termination, not the exit code of a non-child.
        # Only systemd and the wrapper can confirm a successful drain.
        if self.returncode is not None:
            return self.returncode
        return 1 if self.handle.closed or self.poller.poll(0) else None

    def close(self):
        self.handle.close()

    def stop(self):
        require(self.poll() is None, "origin exited before drain")
        request("stop", self.unit)
        wait_for(lambda: self.err.read_bytes().startswith(CLOSED), "missing service stop")

    def collect(self):
        wait_for(lambda: not self.group.parent.exists() and state(self.unit)["ActiveState"] == "inactive",
                 "unit did not retire")
        final = state(self.unit)
        require(final["ActiveState"] == "inactive" and final["SubState"] == "dead"
                and final["Result"] == "success" and final["MainPID"] == "0"
                and final["ExecMainStatus"] == final["NRestarts"] == "0" and self.poller.poll(0),
                f"{self.unit} did not stop cleanly")
        require(self.err.read_bytes() == CLOSED + b"service: child exited 0\n", "failed child drain")
        self.totals.update(outcomes.parse("C#", self.out.read_bytes()))
        self.returncode = int(final["ExecMainStatus"])

    async def shutdown(self):
        try:
            await asyncio.to_thread(self.stop)
            await asyncio.to_thread(self.collect)
        finally:
            self.close()


def launch(port, totals):
    """Wait for LISTEN without adding any HTTP traffic to the trial."""
    require(type(port) is int and port in receipt.GENERATIONS and not totals, "unexpected origin")
    instance = Instance(port, totals)
    unit = instance.unit
    require(state(unit)["ActiveState"] == "inactive" and not instance.out.read_bytes()
            and not instance.err.read_bytes(), f"expected fresh {unit}")
    request("start", unit)
    wait_for(lambda: live.connections(port) == [1, 0], f"{unit} did not listen")
    current = state(unit)
    require(current["ActiveState"] == "active" and current["SubState"] == "running",
            f"expected active {unit}")
    parent = receipt.unit_path(port, current["ControlGroup"], Path("/sys/fs/cgroup"))
    instance.group = parent / "origin"
    instance.sample = receipt.snapshot(port, group=parent)
    require(instance.sample["wrapper_pid"] == int(current["MainPID"]), "unexpected main process")
    instance.pid = instance.sample["origin"]["identity"]["pid"]
    instance.handle = os.fdopen(os.pidfd_open(instance.pid), "rb", buffering=0)
    instance.poller = select.poll()
    instance.poller.register(instance.handle, select.POLLIN)
    return instance


async def stop(instance, marks):
    await asyncio.to_thread(instance.stop)
    marks.extend(("stop", "closed"))


async def drained(instance, marks):
    await asyncio.to_thread(instance.collect)
    marks.extend(("exited", "stopped"))
    totals = instance.totals
    require(totals["Completed"] == sum(totals.values()) == 4, "unexpected exchange counts")
    return totals


async def capture():
    ports = iter(receipt.PORTS)
    samples = []

    @asynccontextmanager
    async def start(marks):
        instance = await asyncio.to_thread(launch, next(ports), {})
        try:
            samples.append(instance.sample)
            marks.append("ready")
            yield instance.port, instance
        finally:
            instance.close()

    report = await live.exercise(start, stop, drained)
    receipt.check(samples)
    return dict(report, samples=samples)


if __name__ == "__main__":
    require({name for _, name in socket.if_nameindex()} == {"lo"}, "requires private loopback")
    destination, = map(Path, sys.argv[1:])
    result = asyncio.run(capture())
    with (destination / "report.json").open("x") as file:
        print(json.dumps(result, indent=2), file=file)
    with (destination / "live.trace").open("x") as file:
        file.write(live.trace(result))
