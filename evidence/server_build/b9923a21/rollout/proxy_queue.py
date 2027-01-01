"""Hold one GET per steady lane on the private nginx listener across controller loss."""
import asyncio
from contextlib import ExitStack
import os
from pathlib import Path
import signal
from time import monotonic_ns

from bench.rollout.receipts.replay import require
from bench.soak import run
from bench.soak.origin import capacity, demand, proxied, sockets
from . import pressure, takeover
from .run import driver, RC9, targets

MARKS = ("held", "reload", "first", "paused", "queued", "lost", "takeover", "preserved",
         "resumed", "answered", "fresh", "released", "exited", "stopped")


def queues(master, port):
    # The frozen template uses SO_REUSEPORT. The two listening sockets have
    # separate accept queues at one address. Match both to the same master.
    process = Path("/proc") / str(master)
    endpoint = f"{sockets.LOOPBACK:08X}:{port:04X}"
    depths = {}
    for line in (process / "net/tcp").read_text().splitlines()[1:]:
        fields = line.split()
        if fields[1] == endpoint and fields[3] == sockets.LISTEN:
            depths[fields[9]] = int(fields[4].split(":")[1], 16)
    owned = {str(fd.readlink()) for fd in (process / "fd").iterdir()}
    require(len(depths) == 2 and all(f"socket:[{ino}]" in owned for ino in depths),
            "expected two master-owned nginx listeners")
    return depths


def worker_state(pid, master):
    status = (Path("/proc") / pid / "status").read_text().splitlines()
    fields = dict(line.split(":", 1) for line in status)
    require(int(fields["PPid"]) == master, "expected our private nginx worker")
    return fields["State"].split()[0]


class ProxyQueue(pressure.Pressure):
    async def reload(self, index, now, step):
        await self.request_reload(index, step)
        workers = self.state()[0][2:]
        require(len(workers) == 2, "expected both successor workers")
        step["paused_workers"] = workers
        peers = [proxied.Peer(self.port) for _ in range(demand.LANES)]
        try:
            with ExitStack() as paused:
                for worker in workers:
                    # Pin each process before checking its parent. Resume even
                    # if the observer or a client fails partway through setup.
                    fd = os.pidfd_open(int(worker))
                    paused.callback(os.close, fd)
                    require(worker_state(worker, self.master.pid) != "T", "already stopped")
                    signal.pidfd_send_signal(fd, signal.SIGSTOP)
                    paused.callback(signal.pidfd_send_signal, fd, signal.SIGCONT)
                await driver.until(lambda: all(worker_state(w, self.master.pid) == "T" for w in workers))
                step["paused"] = now()
                step["initial"] = queues(self.master.pid, self.port)
                for tag, peer in enumerate(peers):
                    peer.ordinal = tag
                    await peer.begin(b"GET /echo?%d" % tag, b"Connection: close\r\n")
                    await peer.writer.drain()
                step["before"] = queues(self.master.pid, self.port)
                step["queued"] = now()
                await self.lose_controller(now, step)
                step["after"] = queues(self.master.pid, self.port)
                require(all(worker_state(w, self.master.pid) == "T" for w in workers), "worker resumed early")
                step["preserved"] = now()
            step["resumed"] = now()
            # Read each original stream directly. No get(), reopen or retry.
            step["replies"] = []
            for tag, peer in enumerate(peers):
                await peer.final(b"?%d" % tag)
                peer.close()
                step["replies"].append(tag)
            await capacity.logged(self.root / "attempts.log", demand.LANES)
            step["empty"] = queues(self.master.pid, self.port)
            step["answered"] = now()
        finally:
            for peer in peers:
                peer.close()

    async def exercise(self, row, start):
        async with asyncio.timeout(10):
            await driver.swap(self, 0, self.hosts[0], lambda: monotonic_ns() - start, row["step"])
            row["free"] = int(await run.ask(self.origins[1], b"/free"))
            await capacity.logged(self.root / "attempts.log", demand.LANES + 2)


def check_queue(row):
    step = row["step"]
    times = [demand.count(step, k) for k in MARKS]
    require(all(a < b for a, b in zip(times, times[1:])), "wrong proxy queue order")
    initial = step["initial"]
    require(len(initial) == 2 and all(k.isdecimal() and int(k) > 0 for k in initial),
            "missing reuseport listener")
    for key, count in (("initial", 0), ("before", demand.LANES), ("after", demand.LANES), ("empty", 0)):
        depths = step[key]
        require(depths.keys() == initial.keys() and all(type(n) is int and n >= 0 for n in depths.values())
                and sum(depths.values()) == count, "wrong proxy listener or queue depth")
    require(step["before"] == step["after"], "changed queue distribution")
    workers = row["workers"][2:]
    require(step["paused_workers"] == workers, "different replacement workers")
    tags = list(range(demand.LANES))
    require(step["replies"] == tags and all(type(n) is int for n in step["replies"]), "missing checked reply")
    lines = row["attempts"]
    require(len(lines) == demand.LANES + 2, "missing or extra attempt")
    takeover.check_probes(row, *lines[-2:])
    seen = []
    for line in lines[:-2]:
        pid, fields = line.split(" ", 1)
        require(pid in workers, "wrong proxy worker")
        seen.append(fields)
    expected = [f"{i} GET /echo PASSED 127.0.0.1:{row['ports'][1]} 200 200" for i in tags]
    require(sorted(seen) == sorted(expected), "wrong queued request identity or route")


def validate(rows):
    pair = targets(RC9)
    traces = []
    for row, direction, builds in zip(rows, pressure.DIRECTIONS, (pair, pair[::-1]), strict=True):
        require("failure" not in row and row.get("checked_after") is True, "unfinished rehearsal")
        require(row["direction"] == direction and row["builds"] == [b.identity() for b in builds],
                "wrong build or direction")
        takeover.check_control(row, pressure.template())
        check_queue(row)
        takeover.check_counts(row, row["step"]["credit_queries"] + 1, demand.LANES + 2)
        traces.append(f'trace "{direction} with queued clients"\n  from scenario 1 seed 0\n  observes '
                      + ", ".join(MARKS) + "\n  expect holds\n"
                      + "".join(f"  {mark} {i}\n" for i, mark in enumerate(MARKS)))
    return "\n".join(traces)


def capture(archives, nginx, rows):
    pressure.exercise(archives, nginx, rows, ProxyQueue)
    return validate(rows)


if __name__ == "__main__":
    pressure.main(capture, validate, __doc__)
