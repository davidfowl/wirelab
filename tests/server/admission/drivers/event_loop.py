"""The #155 companion to idle_slots.busy, with one event loop for all clients."""
import asyncio
from io import BytesIO
import socket
from time import monotonic_ns

from tests.library.consumers import HELLO, response
from tests.library.idle_slots import BUSY_PAUSE_MS, BUSY_ROUNDS, GET

IO_TIMEOUT = 15
ERRORS = (AssertionError, OSError, asyncio.IncompleteReadError, asyncio.LimitOverrunError)


async def connect(port):
    async with asyncio.timeout(IO_TIMEOUT):
        reader, writer = await asyncio.open_connection("127.0.0.1", port)
    # asyncio enables TCP_NODELAY. Match the original blocking socket instead.
    writer.get_extra_info("socket").setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 0)
    return reader, writer


async def reply(reader: asyncio.StreamReader):
    # Bound this to the one known example reply and reuse the original verifier.
    head = await reader.readuntil(b"\r\n\r\n")
    body = await reader.readexactly(len(HELLO))
    response(BytesIO(head + body), 200, HELLO)


async def pause(ms):
    before = monotonic_ns()
    deadline = before + ms * 1_000_000
    # An event loop timer can fire up to one clock resolution early.
    while (remaining := deadline - monotonic_ns()) > 0:
        await asyncio.sleep(remaining / 1e9)
    return [before, monotonic_ns()]


async def admit(port, timing):
    timing["start"] = monotonic_ns()
    try:
        reader, writer = await connect(port)
        try:
            timing["connected"] = monotonic_ns()
            timing["port"] = writer.get_extra_info("sockname")[1]
            async with asyncio.timeout(IO_TIMEOUT):
                writer.write(GET)
                await writer.drain()
                timing["sent"] = monotonic_ns()
                await reply(reader)
                timing["received"] = monotonic_ns()
        finally:
            writer.close()
    except ERRORS as error:
        timing.update(failed=monotonic_ns(), error=repr(error))


async def run(port, slots, trace, split):
    clients = []
    trace.update(clients=[], waiter={})
    trace.pop("first", None)

    async def exchange(index, number):
        reader, writer = clients[index]
        row = trace["clients"][index]
        data = GET[1:] if split and number else GET
        if split and number < BUSY_ROUNDS:
            data += GET[:1]
        async with asyncio.timeout(IO_TIMEOUT):
            start = monotonic_ns()
            row["sends"].append(start)
            if split and number < BUSY_ROUNDS:
                row["prefix"].append(start)
            writer.write(data)
            await writer.drain()
            if number:
                row["sent"].append(monotonic_ns())
            await reply(reader)
            row["replies"].append(monotonic_ns())

    def fail(index, number, error):
        failure = dict(index=index, number=number, failed=monotonic_ns(), error=repr(error))
        trace["clients"][index]["failure"] = failure
        trace.setdefault("first", failure)

    async def work(index):
        row = trace["clients"][index]
        try:
            for number in range(1, BUSY_ROUNDS + 1):
                try:
                    await exchange(index, number)
                except ERRORS as error:
                    fail(index, number, error)
                    return
                row["sleep"].append(await pause(BUSY_PAUSE_MS))
        finally:
            clients[index][1].close()

    try:
        for _ in range(slots):
            reader, writer = await connect(port)
            clients.append((reader, writer))
            row = dict(port=writer.get_extra_info("sockname")[1], sends=[], sent=[], replies=[], sleep=[])
            if split:
                row["prefix"] = []
            trace["clients"].append(row)
        for index in range(slots):
            try:
                await exchange(index, 0)
            except ERRORS as error:
                fail(index, 0, error)
                raise

        async with asyncio.TaskGroup() as group:
            for index in range(slots):
                group.create_task(work(index))
            await pause(200)
            group.create_task(admit(port, trace["waiter"]))
    finally:
        for _, writer in clients:
            writer.close()

    waiter = trace["waiter"]
    if "first" in trace or "error" in waiter:
        raise AssertionError(trace.get("first", waiter))
    longest = max(start - end for row in trace["clients"]
                  for start, end in zip(row["sends"][1:], row["replies"][:-1], strict=True))
    return (waiter["received"] - waiter["start"]) / 1e9, longest / 1e6


def busy(port, slots, *, trace, split=False):
    return asyncio.run(run(port, slots, trace, split))
