"""Two archived handoffs at the configured backlog, only in a private Linux namespace."""
import asyncio
from contextlib import ExitStack
from functools import partial
import multiprocessing
from pathlib import Path
import resource
import socket
import sys

from bench.rollout.receipts.replay import require
from bench.soak import run
from bench.soak.origin import CONNECTIONS, admission, sockets
from bench.soak.origin.split import queueing
from . import pressure, samples

DEPTH = queueing.BACKLOG
DIRECT = CONNECTIONS - pressure.NEW
MARKS = ("full", "queued", "lost", "takeover", "retained", "vacancy", "answered", "empty", "fresh", "stopped")


def clients(channel):
    """A client-only process owns the original sockets across controller loss."""
    with channel:
        for _ in pressure.DIRECTIONS:
            port = channel.recv()
            with ExitStack() as stack:
                peers = []
                for index in range(DEPTH):
                    peer = stack.enter_context(socket.socket())
                    peer.settimeout(2)
                    peer.connect(("127.0.0.1", port))
                    peer.sendall(b"GET /echo?%d HTTP/1.1\r\nHost: a\r\nConnection: close\r\n\r\n" % index)
                    peers.append(peer)
                channel.send(len(peers))
                require(channel.recv() == "read", "missing release")
                replies = []
                for index, peer in enumerate(peers):
                    with peer.makefile("rb") as stream:
                        data = stream.read(1024)
                    peer.close()
                    head, separator, body = data.partition(b"\r\n\r\n")
                    require(head.startswith(b"HTTP/1.1 200 ") and separator and body == b"?%d" % index
                            and b"content-length: %d" % len(body) in head.lower().split(b"\r\n")
                            and len(data) < 1024, "wrong queued reply or missing EOF")
                    replies.append(int(body[1:]))
                channel.send(replies)


class Backlog(pressure.Pressure):
    def __init__(self, *args, channel):
        super().__init__(*args)
        self.clients = channel

    def observe(self):
        if self.groups[0] is not None:
            for group, host, records in zip(self.groups, self.hosts, self.records, strict=True):
                records.append(samples.sample(group, host.pid))

    async def lose_controller(self, now, step):
        origin = self.origins[1]
        proof = step["backlog"] = dict(grants=[], finals=[], readings=[], base_ns=self.base_ns)

        def sample():
            row = queueing.reading(self.hosts[1].pid, origin, check_backlog=True)
            proof["readings"].append(row)
            return row["queued"]

        def exchange(message):
            self.clients.send(message)
            require(self.clients.poll(2), "client process did not answer")
            return self.clients.recv()

        with ExitStack() as stack:
            holders = [run.Peer(origin) for _ in range(DIRECT)]
            for peer in holders:
                stack.callback(peer.close)
            await asyncio.gather(*(admission.begin(p, b"Content-Length: 1", proof["grants"]) for p in holders))
            require(sample() == 0, "origin queue not initially empty")
            proof["sent"] = exchange(origin)
            require(sample() == DEPTH, "configured queue depth not observed")
            self.observe()
            proof["queued"] = now()
            await super().lose_controller(now, step)
            require(sample() == DEPTH, "queue changed before releasing slots")
            proof["retained"] = now()
            # This marks the start of releasing the direct uploads. Only
            # the later replies establish that slots actually became free.
            proof["vacancy"] = now()
            for peer in holders:
                peer.writer.write(b"x")
            await asyncio.gather(*(admission.finish(p, b"x", 200, proof["finals"]) for p in holders))
            proof["replies"] = exchange("read")
            proof["answered"] = now()
            require(sample() == 0, "queue not drained")
            self.observe()
            proof["empty"] = now()

    async def exercise(self, row, start):
        self.base_ns = start
        if self.groups[0] is not None:
            row["pids"] = [host.pid for host in self.hosts]
            self.records = row["limits"] = [[], []]
            self.observe()
        await super().exercise(row, start)


def check_queue(row):
    step = row["step"]
    data = step["backlog"]
    require(data["grants"] == [100] * DIRECT and data["finals"] == [200] * DIRECT,
            "missing original reservation or final")
    require(data["sent"] == DEPTH and data["replies"] == list(range(DEPTH))
            and all(type(n) is int for n in data["replies"]), "wrong queued clients")
    first, before, after, last = data["readings"]
    base = data["base_ns"]
    previous = step["before"]
    for sample, depth, event in ((first, 0, None), (before, DEPTH, data["queued"]),
                                 (after, DEPTH, data["retained"]), (last, 0, data["empty"])):
        sockets.validate(sample["listener"])
        require(sample["listener"] == first["listener"] and sample["listener"]["port"] == row["ports"][1],
                "different listener")
        require(sample["queued"] == sample["ss_queued"] == depth and sample["syn_recv"] == 0,
                "unconfirmed queue depth")
        require(sample["backlog"] == first["backlog"] and sample["backlog"] in (0, DEPTH)
                and sample["somaxconn"] >= DEPTH, "different configured queue")
        require(sample["soft"] == sample["hard"] == queueing.NOFILE
                and 0 < sample["sockets"] <= sample["fds"] <= queueing.NOFILE - queueing.RESERVE,
                "descriptor budget")
        require(all(sample[key] == first[key] for key in queueing.COUNTERS), "listen drops or overflows")
        require(previous < sample["began_ns"] - base <= sample["ended_ns"] - base, "sample order")
        previous = sample["ended_ns"] - base
        if event is not None:
            require(previous <= event, "mark before sample")
    require(first["active"] == CONNECTIONS and before["active"] == after["active"] == CONNECTIONS + DEPTH,
            "missing established clients")
    require(before["sockets"] == after["sockets"] == first["sockets"] and
            after["began_ns"] - base >= step["takeover"] and last["began_ns"] - base >= data["answered"],
            "wrong takeover bracket")
    order = (step["before"], data["queued"], step["lost"], step["takeover"], data["retained"],
             data["vacancy"], data["answered"], data["empty"], step["after"])
    require(all(type(t) is int for t in order) and
            all(a < b for a, b in zip(order, order[1:])), "wrong queue order")
    return first["backlog"] == DEPTH


def check_limits(rows):
    identities = []
    for row in rows:
        step = row["step"]
        data = step["backlog"]
        base = data["base_ns"]
        require("limits" in row, "missing hosted resource observations")
        old, new = row["limits"]
        for pid, readings in zip(row["pids"], (old, new), strict=True):
            samples.validate(readings)
            initial, full, empty = readings
            require(pid == initial["identity"]["pid"], "wrong origin process")
            require(base <= initial["began_ns"] <= initial["ended_ns"] <= base + step["held"]
                    and data["readings"][1]["ended_ns"] <= full["began_ns"] <= full["ended_ns"] <= base + data["queued"]
                    and data["readings"][3]["ended_ns"] <= empty["began_ns"] <= empty["ended_ns"] <= base + data["empty"],
                    "wrong resource sampling interval")
            identities.append(initial["identity"])
        require(new[1]["sockets"] == data["readings"][1]["sockets"], "replacement socket count changed")
        for left, right in zip(old, new, strict=True):
            require(left["ended_ns"] <= right["began_ns"], "overlapping origin readings")
    for key in ("pid", "group_inode"):
        require(len({r[key] for r in identities}) == 4, "different process and cgroup per origin required")


def validate(rows, *, hosted=False):
    pressure.check_pressure(rows, DIRECT + DEPTH)
    if hosted or any("limits" in row for row in rows):
        check_limits(rows)
    traces = []
    for row in rows:
        confirmed = check_queue(row)
        print(row["direction"], f"{DEPTH} original replies, effective listen limit",
              DEPTH if confirmed else "unconfirmed (ss reported zero)", file=sys.stderr)
        traces.append(f'trace "{row["direction"]} at configured depth"\n  from scenario 1 seed 0\n  observes '
                      + ", ".join(MARKS) + "\n  expect holds\n"
                      + "".join(f"  {m} {i}\n" for i, m in enumerate(MARKS)))
    return "\n".join(traces)


def capture(archives, nginx, rows, *, groups=None):
    require({n for _, n in socket.if_nameindex()} == {"lo"}, "use tools/netns.py")
    # Fork only the extra clients with a larger FD allowance. The controller,
    # both origins and nginx retain the original 512 soft and hard limits.
    ctx = multiprocessing.get_context("fork")
    parent, child = ctx.Pipe()
    worker = ctx.Process(target=clients, args=(child,))
    worker.start()
    child.close()
    with parent:
        try:
            resource.setrlimit(resource.RLIMIT_NOFILE, (queueing.NOFILE, queueing.NOFILE))
            pressure.exercise(archives, nginx, rows, partial(Backlog, channel=parent), groups)
            worker.join(2)
            require(worker.exitcode == 0, "queue clients failed")
        finally:
            if worker.is_alive():
                worker.kill()
            worker.join()
    return validate(rows, hosted=groups is not None)


if __name__ == "__main__":
    hosted = sys.argv[1:2] == ["--hosted"]
    groups = None
    if hosted:
        sys.argv.pop(1)
        if sys.argv[1:2] != ["--replay"]:
            prefix = sys.argv.pop(1)
            groups = {direction: [Path(f"{prefix}-{direction}-{i}") for i in range(2)]
                      for direction in pressure.DIRECTIONS}
    observations = pressure.main(partial(capture, groups=groups), partial(validate, hosted=hosted))
    if not all(check_queue(row) for row in observations):
        raise SystemExit(3)
