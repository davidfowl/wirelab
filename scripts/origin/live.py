"""Drain one archived RC10 writer while a second service keeps answering on private loopback."""
import asyncio
from contextlib import asynccontextmanager, suppress
from functools import partial
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory

from bench.rollout.canary.trial import free_port
from bench.rollout.receipts.reload.run import until
from bench.rollout.receipts.replay import require
from bench.soak import run
from bench.soak.origin import admission, outcomes, reload
from evidence.server_build import edge, reader
from evidence.server_build.b9923a21.rollout.takeover import target


def connections(port):
    return reload.endpoint(Path("/proc/net/tcp").read_text(), port)


@asynccontextmanager
async def service(command, marks):
    port = free_port()
    child = await asyncio.create_subprocess_exec(
        sys.executable, "-B", Path(__file__).with_name("service.py"), *command,
        str(port), str(run.WORKERS), str(run.BUDGET), "--outcomes", start_new_session=True,
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        await until(lambda: connections(port) == [1, 0] or child.returncode is not None)
        require(child.returncode is None, "service exited before listening")
        marks.append("ready")
        yield port, child
    except BaseException:
        # Each test wrapper and its child have a private process group.
        with suppress(ProcessLookupError):
            os.killpg(child.pid, signal.SIGKILL)
        await child.wait()
        raise


async def ready(*ports):
    for port in ports:
        require(await run.ask(port, b"/free") == str(run.BUDGET).encode(), "expected full credit")


async def stop(child, marks):
    child.terminate()
    marks.append("stop")
    require(await child.stderr.readline() == b"service: stdin closed\n", "missing service stop")
    marks.append("closed")


async def drained(child, marks):
    require(await child.stderr.readline() == b"service: child exited 0\n", "failed child drain")
    marks.append("exited")
    output, log = await child.communicate()
    require(child.returncode == 0 and not log, "failed service drain")
    marks.append("stopped")
    totals = outcomes.parse("C#", output)
    require(totals["Completed"] == sum(totals.values()) == 4, "unexpected exchange counts")
    return totals


async def exercise(start, request_stop, collect):
    original, replacement = [], []
    async with start(original) as (old, first), start(replacement) as (new, second):
        # This short-lived readiness helper owns neither service's stop pipe.
        subprocess.run([sys.executable, "-B", "-m", "scripts.origin.live", "--ready", str(old), str(new)],
                       stdin=subprocess.DEVNULL, check=True, timeout=10)
        for marks in (original, replacement):
            marks.append("helper_exit")
        async with asyncio.timeout(10):
            await ready(old, new)
            for marks in (original, replacement):
                marks.append("served")
            upload = run.Peer(old)
            statuses = []
            try:
                await admission.begin(upload, b"Content-Length: 2", statuses)
                upload.writer.write(b"a")
                await upload.writer.drain()
                require(int(await run.ask(old, b"/free")) == run.BUDGET - 2, "missing reservation")
                await request_stop(first, original)
                await until(lambda: connections(old) == [0, 1])
                require(await run.ask(new, b"/echo?live") == b"?live", "other service unavailable")
                upload.writer.write(b"b")
                await admission.finish(upload, b"ab", 200, statuses)
            finally:
                upload.close()
            outgoing = await collect(first, original)
            await ready(new)
            await request_stop(second, replacement)
            survivor = await collect(second, replacement)
            return dict(upload=statuses, outcomes=[outgoing, survivor], traces=[original, replacement],
                        exits=[first.returncode, second.returncode])


def trace(report):
    lines = []
    for index, marks in enumerate(report["traces"], 1):
        lines.extend([f'trace "origin {index}"', "  from scenario 1 seed 0",
                      "  observes ready, helper_exit, served, stop, closed, exited, stopped",
                      "  expect holds"])
        lines.extend(f"  {mark} {position}" for position, mark in enumerate(marks))
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    require({name for _, name in socket.if_nameindex()} == {"lo"}, "requires tools/netns.py")
    if sys.argv[1:2] == ["--ready"]:
        asyncio.run(ready(*map(int, sys.argv[2:])))
    else:
        archive, = sys.argv[1:]
        build = target()
        require(reader._runtime() == "11.0.1", "expected the RC10 runtime")
        with TemporaryDirectory() as tmp:
            command, check = edge.stage(Path(tmp), Path(archive), build)
            check()
            report = asyncio.run(exercise(partial(service, command), stop, drained))
            check()
            print(json.dumps(dict(archive=build.digest, **report)), file=sys.stderr)
            sys.stdout.write(trace(report))
