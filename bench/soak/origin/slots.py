"""Hold uploads on every slot and check that a waiter needs exactly one release."""
import argparse
import asyncio
import json
from time import monotonic_ns

from bench.soak import run
from . import CONNECTIONS, admission

# Same quiet interval and progress bound as tests/library/isolation.py.
QUIET_SECONDS = .25
WINDOW_SECONDS = 1


async def check(port, occupied, limit, row):
    peers = [run.Peer(port) for _ in range(occupied)]
    waiter = run.Peer(port)
    row.update(occupied=occupied, connections=limit, admitted=0, finished=0)

    async def begin(peer):
        await admission.begin(peer, b"Content-Length: 8", [])
        row["admitted"] += 1

    async def finish(i):
        data = i.to_bytes(8)
        peers[i].writer.write(data)
        await admission.finish(peers[i], data, 200, [])
        peers[i].close()
        row["finished"] += 1

    async def reply():
        status, head = await waiter.head()
        if status != 200 or b"content-length: 8" not in head.split(b"\r\n"):
            raise ValueError("wrong waiter response")
        if await waiter.reader.read() != b"?waiting":
            raise ValueError("wrong waiter body")

    try:
        # Each direct 100 confirms admission. A TCP handshake alone could queue.
        await asyncio.gather(*(begin(peer) for peer in peers))
        await waiter.open()
        start = monotonic_ns()
        waiter.writer.write(b"GET /echo?waiting HTTP/1.1\r\nHost: a\r\nConnection: close\r\n\r\n")
        await waiter.writer.drain()
        if occupied == limit:
            try:
                await asyncio.wait_for(waiter.reader.read(1), QUIET_SECONDS)
            except TimeoutError:
                pass
            else:
                raise ValueError("waiter saw data or EOF while every slot was occupied")
            start = monotonic_ns()
            await finish(0)
        await asyncio.wait_for(reply(), WINDOW_SECONDS)
        row["waiter_ns"] = monotonic_ns() - start
        row["finished_before_get"] = row["finished"]
        await asyncio.gather(*(finish(i) for i in range(row["finished"], occupied)))
        row["free"] = int(await run.ask(port, b"/free"))
        if row["free"] != run.BUDGET or row["waiter_ns"] >= WINDOW_SECONDS * 1_000_000_000:
            raise ValueError("credit or waiter deadline missed")
    finally:
        for peer in [*peers, waiter]:
            peer.close()


def exercise(name, occupied, limit):
    row = dict(server=name, workers=None if name == "C#" else occupied, drained=False)
    try:
        with admission.origin_server(name, occupied, run.BUDGET, connections=limit) as port:
            asyncio.run(asyncio.wait_for(check(port, occupied, limit, row), 10))
        row["drained"] = True
    finally:
        print(json.dumps(row), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("server", choices=run.SERVERS)
    args = parser.parse_args()
    exercise(args.server, 8, 9)
    exercise(args.server, 8, 8)
    exercise(args.server, CONNECTIONS, CONNECTIONS)
