"""Lose the reload controller at nginx's shared request limit, in both directions."""
import argparse
import asyncio
from contextlib import ExitStack
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic_ns

from bench.rollout.receipts.replay import require
from bench.soak import run
from bench.soak.origin import capacity, demand, proxied
from evidence.server_build import edge
from . import takeover
from .run import driver, RC9, targets

NEW = capacity.LIMIT - 1  # The other place belongs to driver.swap's old POST.
DIRECTIONS = ("promotion", "rollback")
MARKS = ("held", "reload", "first", "full", "before", "lost", "takeover", "after",
         "returned", "fresh", "released", "exited", "stopped", "finished")


def template():
    # As in bench.soak.origin.reload, expected limit refusals are notices.
    # Preserve the master's fail-on-error check and the paced offer IDs.
    return driver.template().replace("limit_conn_status 503;",
                                     "limit_conn_status 503;\n            limit_conn_log_level notice;")


async def hold(peer, i):
    peer.ordinal = i
    await peer.begin(b"POST /sum", b"Connection: close\r\nContent-Length: 2\r\n")
    peer.writer.write(bytes([i]))
    await peer.writer.drain()


class Pressure(takeover.Standby):
    def route(self, generation):
        self.config.write_text(template().replace("EDGE_PORT", str(self.port))
                               .replace("ORIGIN_PORT", str(self.origins[generation])))

    async def refuse(self, tag, count):
        peer = proxied.Peer(self.port)
        try:
            peer.ordinal = tag
            await peer.begin(b"GET /echo?busy", b"Connection: close\r\n")
            status, head = await peer.head()
            require(status == 503 and b"content-length: 5" in head.split(b"\r\n")
                    and b"x-wirelab-upstream:" not in head and await peer.reader.read() == b"busy\n",
                    "expected nginx busy response")
        finally:
            peer.close()
        await capacity.logged(self.root / "attempts.log", count)

    async def reload(self, index, now, step):
        await self.request_reload(index, step)
        await asyncio.gather(*(hold(peer, i) for i, peer in self.holders.items()))
        readings = step["fill"] = []
        async with asyncio.timeout(1):
            while True:
                readings.append(int(await run.ask(self.origins[1], b"/free")))
                if readings[-1] == run.BUDGET - 2 * NEW:
                    break
                await asyncio.sleep(.005)
        step["full"] = now()
        await self.refuse(-3, 1)
        step["held_before_loss"] = int(await run.ask(self.origins[0], b"/free"))
        step["credit_queries"] += 1
        step["before_free"] = int(await run.ask(self.origins[1], b"/free"))
        step["before"] = now()
        await self.lose_controller(now, step)
        await self.refuse(-4, 2)
        step["after_free"] = int(await run.ask(self.origins[1], b"/free"))
        step["after"] = now()
        # Free one new place for the fresh GET. Keep the old POST pending
        # until the replacement actually responds, as in the original swap.
        await capacity.release(1, self.holders[1], step)
        await capacity.logged(self.root / "attempts.log", 3)
        step["returned_free"] = int(await run.ask(self.origins[1], b"/free"))
        step["returned"] = now()

    async def exercise(self, row, start):
        step = row["step"]
        step["checked"] = 0
        self.holders = {i: proxied.Peer(self.port) for i in range(1, NEW + 1)}

        def now():
            return monotonic_ns() - start

        try:
            async with asyncio.timeout(10):
                await driver.swap(self, 0, self.hosts[0], now, step)
                step["remaining_free"] = int(await run.ask(self.origins[1], b"/free"))
                await asyncio.gather(*(capacity.release(i, peer, step)
                                       for i, peer in self.holders.items() if i != 1))
                await capacity.logged(self.root / "attempts.log", NEW + 4)
                row["free"] = int(await run.ask(self.origins[1], b"/free"))
                step["finished"] = now()
        finally:
            for peer in self.holders.values():
                peer.close()


def check_attempts(row):
    workers = row["workers"][2:]
    lines = row["attempts"]
    require(len(lines) == NEW + 4, "missing or extra attempts")
    takeover.check_probes(row, lines[3], lines[4])
    attempts = []
    for line in lines[:3] + lines[5:]:
        pid, fields = line.split(" ", 1)
        require(pid in workers, "wrong pressure worker")
        attempts.append(fields)
    require(attempts[:2] == [f"{tag} GET /echo REJECTED - - 503" for tag in (-3, -4)],
            "missing or forwarded refusal")
    posts = [f"{i} POST /sum PASSED 127.0.0.1:{row['ports'][1]} 200 200" for i in range(1, NEW + 1)]
    require(attempts[2] == posts[0] and sorted(attempts[3:]) == sorted(posts[1:]),
            "wrong upload identity, release order or upstream")


def validate(rows):
    require(all("backlog" not in row["step"] for row in rows), "use the backlog replay")
    return check_pressure(rows, 0)


def check_pressure(rows, extra_completed):
    pair = targets(RC9)
    traces = []
    for row, direction, builds in zip(rows, DIRECTIONS, (pair, pair[::-1]), strict=True):
        require("failure" not in row and row.get("checked_after") is True, "unfinished rehearsal")
        require(row["direction"] == direction and row["builds"] == [b.identity() for b in builds],
                "wrong build or direction")
        takeover.check_control(row, template())
        step = row["step"]
        times = [step[m] for m in MARKS]
        require(all(type(t) is int for t in times) and all(a < b for a, b in zip(times, times[1:])),
                "wrong pressure order")
        free = run.BUDGET - 2 * NEW
        fill = step["fill"]
        require(fill and all(type(n) is int and free < n <= run.BUDGET and n % 2 == 0 for n in fill[:-1])
                and fill[-1] == step["before_free"] == step["after_free"] == free
                and step["held_before_loss"] == run.BUDGET - 2
                and step["returned_free"] == step["remaining_free"] == free + 2, "wrong pressure credit")
        require(demand.count(step, "credit_queries") >= 4 and step["checked"] == NEW,
                "missing credit check or upload")
        check_attempts(row)
        # New origin sees NEW uploads, one fresh GET, the fill polls and
        # five direct reads (before, after, returned, remaining and final).
        takeover.check_counts(row, step["credit_queries"] + 1, NEW + 1 + len(fill) + 5 + extra_completed)
        traces.append(takeover.trace(f"{direction} under pressure"))
    return "\n".join(traces)


def capture(archives, nginx, rows):
    exercise(archives, nginx, rows, Pressure)
    return validate(rows)


def exercise(archives, nginx, rows, controller, groups=None):
    pair = targets(RC9)
    edge.distinct(pair[0].record, pair[0].digest, pair[1])
    for direction, order in zip(DIRECTIONS, ((0, 1), (1, 0)), strict=True):
        row = dict(direction=direction, builds=[pair[i].identity() for i in order])
        leaves = groups[direction] if groups else (None, None)
        rows.append(row)
        takeover.environment(nginx, row, template())
        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            commands, checks = zip(*(edge.stage(root / str(i), archives[i], pair[i]) for i in order))
            for check in checks:
                check()
            with ExitStack() as stack:
                ports, hosts = zip(*(driver.start(stack, command, os.sched_getaffinity(0), totals, group)
                                     for command, totals, group in zip(commands, row["outcomes"], leaves, strict=True)))
                proxy = controller(root, [driver.free_port(), *ports], 2)
                proxy.groups = leaves
                proxy.start(nginx.resolve(), stack)
                start = monotonic_ns()
                proxy.supervise(stack, hosts, start)
                row["ports"] = ports
                try:
                    asyncio.run(proxy.exercise(row, start))
                    row["workers"], row["events"] = proxy.state()
                finally:
                    row["attempts"] = (root / "attempts.log").read_text().splitlines()
            row["exits"] = [host.returncode for host in hosts]
            for check in checks:
                check()
            require(edge.fingerprint(nginx) == row["nginx"], "changed nginx")
            row["checked_after"] = True


def main(capture, validate, description=__doc__):
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("--replay", action="store_true")
    parser.add_argument("inputs", nargs="*", type=Path, help="RC9 load ZIP, RC10 writer-half-load ZIP, nginx")
    parser.add_argument("report", type=Path)
    args = parser.parse_args()
    if args.replay:
        if args.inputs:
            parser.error("replay takes a report only")
        report = json.loads(args.report.read_bytes())
        print(validate(report), end="")
    else:
        if len(args.inputs) != 3:
            parser.error("provide both archives, nginx and an unused report path")
        report = []
        with args.report.open("x") as stream:
            try:
                print(capture(args.inputs[:2], args.inputs[2], report), end="")
            except BaseException as exc:
                if report:
                    report[-1]["failure"] = type(exc).__name__
                raise
            finally:
                print(json.dumps(report, indent=2), file=stream)
    return report


if __name__ == "__main__":
    main(capture, validate)
