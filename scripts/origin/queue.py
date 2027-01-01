"""Hold the replacement's private accept queue across one service rollback."""
import asyncio
from contextlib import asynccontextmanager, ExitStack
from contextvars import ContextVar
import multiprocessing
import resource

from bench.rollout.receipts.replay import positive, require
from bench.soak import run
from bench.soak.origin import CONNECTIONS, admission, sockets
from bench.soak.origin.replay import integer
from bench.soak.origin.split import queueing
from evidence.server_build.b9923a21.rollout import backlog

DEPTH = queueing.BACKLOG
CLIENT_NOFILE = 2048
_channel = ContextVar("queue_client")


def _client(channel):
    resource.setrlimit(resource.RLIMIT_NOFILE, (CLIENT_NOFILE, CLIENT_NOFILE))
    channel.send(list(resource.getrlimit(resource.RLIMIT_NOFILE)))
    try:
        backlog.clients(channel)
    except EOFError:
        # The original helper waits for a second direction. This parent
        # closes the channel after verifying the replies to one batch.
        return


def _receive(channel):
    require(channel.poll(5), "queue client did not answer")
    return channel.recv()


@asynccontextmanager
async def clients():
    """Start before nginx. Only the client process needs more descriptors."""
    ctx = multiprocessing.get_context("spawn")
    parent, child = ctx.Pipe()
    worker = ctx.Process(target=_client, args=(child,))
    worker.start()
    child.close()
    try:
        with parent:
            limits = await asyncio.to_thread(_receive, parent)
            token = _channel.set((parent, limits))
            try:
                yield
            finally:
                _channel.reset(token)
        await asyncio.to_thread(worker.join, 2)
        require(worker.exitcode == 0, "queue client failed")
    finally:
        if worker.is_alive():
            worker.kill()
        worker.join()
        worker.close()


async def pressure(pid, port, now, step, change):
    channel, limits = _channel.get()
    data = step["queue"] = dict(pid=pid, client_nofile=limits, readings=[], grants=[], finals=[])

    async def sample(mark, depth):
        row = await asyncio.to_thread(queueing.reading, pid, port, check_backlog=True)
        data["readings"].append(row)
        data[mark] = now()
        require(row["queued"] == row["ss_queued"] == depth and row["backlog"] == DEPTH,
                "unconfirmed listen depth")

    with ExitStack() as stack:
        holders = [run.Peer(port) for _ in range(CONNECTIONS)]
        for peer in holders:
            stack.callback(peer.close)
        await asyncio.gather(*(admission.begin(p, b"Content-Length: 1", data["grants"]) for p in holders))
        await sample("full", 0)
        channel.send(port)
        data["sent"] = await asyncio.to_thread(_receive, channel)
        await sample("queued", DEPTH)
        await change()
        await sample("retained", DEPTH)
        data["vacancy"] = now()
        for peer in holders:
            peer.writer.write(b"x")
        await asyncio.gather(*(admission.finish(p, b"x", 200, data["finals"]) for p in holders))
        channel.send("read")
        data["replies"] = await asyncio.to_thread(_receive, channel)
        data["answered"] = now()
        await sample("empty", 0)
    check(step, port)


def check(step, port):
    data = step["queue"]
    require(positive(data["pid"]) and data["client_nofile"] == [CLIENT_NOFILE] * 2, "invalid queue identity")
    require(data["grants"] == [100] * CONNECTIONS and data["finals"] == [200] * CONNECTIONS,
            "missing holder response")
    require(integer(data["sent"]) == DEPTH and data["replies"] == list(range(DEPTH))
            and all(type(tag) is int for tag in data["replies"]), "missing original queued reply")
    first, before, after, last = data["readings"]
    intervals = ((first, 0, step["held"], data["full"]),
                 (before, DEPTH, data["full"], data["queued"]),
                 (after, DEPTH, step["first"], data["retained"]),
                 (last, 0, data["answered"], data["empty"]))
    for row, depth, start, end in intervals:
        sockets.validate(row["listener"])
        require(row["listener"] == first["listener"] and row["listener"]["port"] == port, "listener changed")
        require(row["began_ns"] <= row["ended_ns"] and integer(start) < integer(row["began_ns"])
                and integer(row["ended_ns"]) <= integer(end), "unbracketed queue reading")
        require(integer(row["queued"]) == integer(row["ss_queued"]) == depth and row["backlog"] == DEPTH
                and row["somaxconn"] >= DEPTH and integer(row["syn_recv"]) == 0, "wrong queue depth")
        require(row["soft"] == row["hard"] == queueing.NOFILE
                and 0 < integer(row["sockets"]) <= integer(row["fds"]) <= queueing.NOFILE - queueing.RESERVE,
                "descriptor budget")
        require(all(integer(row[key]) == first[key] for key in queueing.COUNTERS), "listen drops or overflows")
    require(first["active"] == CONNECTIONS and before["active"] == after["active"] == CONNECTIONS + DEPTH
            and first["sockets"] == before["sockets"] == after["sockets"], "queue clients changed")
    order = [data["queued"], step["reload"], step["helper_exit"], step["first"]]
    require(all(map(positive, order)) and all(a < b for a, b in zip(order, order[1:]))
            and data["retained"] < integer(data["vacancy"]) < data["answered"], "wrong queue order")
    if "fresh" in step:
        require(data["empty"] < integer(step["fresh"]), "fresh reply before queue drained")
