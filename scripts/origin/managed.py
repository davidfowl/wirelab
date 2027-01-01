"""Exercise the installed RC10 service pair on private loopback under systemd."""
import asyncio
from contextlib import asynccontextmanager
import json
from pathlib import Path
import socket
import subprocess
import sys
from types import SimpleNamespace

from bench.rollout.receipts.reload.run import until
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


async def stop(instance, marks):
    request("stop", instance.unit)
    marks.append("stop")
    await until(lambda: instance.err.read_bytes().startswith(CLOSED))
    marks.append("closed")


async def drained(instance, marks):
    await until(lambda: not instance.group.exists() and state(instance.unit)["ActiveState"] == "inactive")
    final = state(instance.unit)
    require(final["ActiveState"] == "inactive" and final["SubState"] == "dead"
            and final["Result"] == "success" and final["MainPID"] == "0"
            and final["ExecMainStatus"] == final["NRestarts"] == "0",
            f"{instance.unit} did not stop cleanly")
    require(instance.err.read_bytes() == CLOSED + b"service: child exited 0\n", "failed child drain")
    marks.extend(("exited", "stopped"))
    instance.returncode = int(final["ExecMainStatus"])
    totals = outcomes.parse("C#", instance.out.read_bytes())
    require(totals["Completed"] == sum(totals.values()) == 4, "unexpected exchange counts")
    return totals


async def capture():
    ports = iter(receipt.PORTS)
    samples = []

    @asynccontextmanager
    async def start(marks):
        port = next(ports)
        unit = f"wirelab-origin@{port}.service"
        log = Path("/run/wirelab-test") / str(port)
        instance = SimpleNamespace(unit=unit, out=log.with_suffix(".out"), err=log.with_suffix(".err"),
                                   returncode=None)
        require(state(unit)["ActiveState"] == "inactive" and not instance.out.read_bytes()
                and not instance.err.read_bytes(), f"expected fresh {unit}")
        request("start", unit)
        await until(lambda: live.connections(port) == [1, 0])
        current = state(unit)
        group = Path(current["ControlGroup"])
        require(current["ActiveState"] == "active" and current["SubState"] == "running"
                and group.is_absolute() and group.name == unit, f"expected active {unit}")
        instance.group = Path("/sys/fs/cgroup") / group.relative_to("/")
        require(instance.group.is_dir(), "missing unit cgroup")
        sample = receipt.snapshot(port)
        require(sample["wrapper_pid"] == int(current["MainPID"]), "unexpected main process")
        samples.append(sample)
        marks.append("ready")
        yield port, instance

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
