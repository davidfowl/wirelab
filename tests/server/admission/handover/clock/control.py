"""Change only when asyncio can observe EOF on the oldest idle connection."""
import argparse
import asyncio
from contextlib import ExitStack
import json
from pathlib import Path
from tempfile import TemporaryFile
from time import monotonic_ns

from ..run import GET, listener
from .capture import join

DELAY_NS = 350_000_000


async def reply(reader):
    head = (await reader.readuntil(b"\r\n\r\n")).lower()
    if (not head.startswith(b"http/1.1 200 ") or b"\r\nconnection: close\r\n" in head
            or b"\r\ncontent-length: 12\r\n" not in head
            or await reader.readexactly(12) != b"Hello World!"):
        raise ValueError("expected a persistent hello response")
    return monotonic_ns()


async def drive(port, row, clients):
    with ExitStack() as stack:
        async def connect():
            reader, writer = await asyncio.open_connection("127.0.0.1", port)
            stack.callback(writer.close)
            return reader, writer

        async def fill():
            # Hold all seven replies open. Only the ninth peer waits for a slot.
            for _ in range(7):
                peer, stream = await connect()
                stream.write(GET)
                await reply(peer)
            waiter, stream = await connect()
            stream.write(GET)
            row["waiter_reply"] = await reply(waiter)

        events = [("connect", monotonic_ns())]
        reader, writer = await connect()
        clients.append((writer.get_extra_info("sockname")[1], events))
        events.append(("send", monotonic_ns()))
        writer.write(GET)
        events.append(("queued", monotonic_ns()))
        events.append(("reply", await reply(reader)))

        paused = row["mode"] == "lost"
        if paused:
            writer.transport.pause_reading()
        task = asyncio.create_task(fill())
        try:
            events.append(("sleep", monotonic_ns(), DELAY_NS))
            await asyncio.sleep(DELAY_NS / 1e9)
            wake = monotonic_ns()
            events.append(("wake", wake))
            if reader.at_eof():
                events.append(("noticed", monotonic_ns()))
            elif paused:
                # A queued write only means write() returned. It says
                # nothing about delivery to the server or the application.
                events.append(("send", monotonic_ns()))
                try:
                    writer.write(GET)
                    events.append(("queued", monotonic_ns()))
                except ConnectionError:
                    pass
                finally:
                    writer.transport.resume_reading()
                try:
                    if await reader.read(1):
                        raise ValueError("second GET received response bytes")
                except ConnectionError:
                    pass
                events.append(("lost", monotonic_ns()))
            await task
            if row["waiter_reply"] > wake or events[-1][0] != row["mode"]:
                raise ValueError("missed waiter or EOF observation window")
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


def observe(program, build, mode):
    row = dict(build=build, mode=mode, waiter_reply=None, selected=None)
    clients = []
    with TemporaryFile(mode="w+") as log:
        with listener(str(program), output=log) as (_, port):
            try:
                asyncio.run(asyncio.wait_for(drive(port, row, clients), timeout=5))
            except (OSError, ValueError, asyncio.IncompleteReadError) as error:
                row["error"] = str(error) or type(error).__name__
        log.seek(0)
        result = join(log, clients)
        if result["selected"]:
            [row["selected"]] = result["selected"]
        if not row["selected"] or not any(e[0] == "retire" for e in row["selected"]["worker"]):
            row.setdefault("error", "missing oldest peer retirement")
            row["client"] = clients[0][1] if clients else []
    return row


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("old", type=Path)
    parser.add_argument("new", type=Path)
    args = parser.parse_args()
    failed = False
    for build, modes in (("old", ("noticed", "lost")), ("new", ("lost", "noticed"))):
        for mode in modes:
            result = observe(getattr(args, build).resolve(strict=True), build, mode)
            print(json.dumps(result, separators=(",", ":")), flush=True)
            failed |= "error" in result
    raise SystemExit(int(failed))
