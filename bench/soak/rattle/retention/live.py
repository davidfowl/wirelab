"""Separate held upload bytes from pages reclaimed on active workers (#254)."""
import argparse
import asyncio
import csv
from pathlib import Path

from bench.soak import run
from bench.soak.rattle.retention.fixed import Fixed, ROUNDS, SLOTS

ORDER = (0, 1, run.WORKERS, 1, run.WORKERS, 0, run.WORKERS, 0, 1)
WATCHDOG = 15


class Live(Fixed):
    async def exchange(self, grants, refusals, clients, probe):
        await asyncio.gather(*(self.reserve(p) for p in grants))
        await probe.get(b"/free", b"0")
        await probe.get(b"/held", b"0")
        await asyncio.gather(*(self.refuse(p) for p in refusals))
        async with asyncio.TaskGroup() as group:
            for peer in grants:
                group.create_task(self.finish(peer))
            for i, peer in enumerate(clients):
                group.create_task(self.client(peer, i))
            # No sum can complete before /release. Exactly eight grants
            # can reach this barrier. A missing participant times out.
            while True:
                held = int(await run.ask(self.port, b"/held"))
                if held == run.BUDGET:
                    break
                if not 0 <= held < run.BUDGET or held % run.LARGEST:
                    raise AssertionError("impossible held byte count")
                await asyncio.sleep(.005)
            await probe.get(b"/held", str(held).encode())
            await probe.get(b"/free", b"0")
            self.held = held
            await probe.get(b"/release", b"released")
        await probe.get(b"/held", b"0")

    async def run(self, seconds):
        grants = [run.Peer(self.port) for _ in range(SLOTS)]
        refusals = [run.Peer(self.port) for _ in range(SLOTS)]
        clients = [run.Peer(self.port) for _ in range(run.STEADY)]
        probe = run.Peer(self.port)
        try:
            async with asyncio.timeout(seconds):
                await self.exchange(grants, refusals, clients, probe)
        finally:
            for peer in [*grants, *refusals, *clients, probe]:
                peer.close()


async def sweep(port, count):
    async def one(index):
        path = b"/trim" if index < count else b"/sweep"
        peer = run.Peer(port)
        try:
            await peer.get(path, path)
        finally:
            peer.close()

    async with asyncio.timeout(WATCHDOG):
        async with asyncio.TaskGroup() as group:
            for i in range(run.WORKERS):
                group.create_task(one(i))


def trial(start, count, emit):
    extra = {}

    def traffic(port, period):
        extra.clear()
        instance = Live(port, period)
        extra["traffic"] = instance
        return instance

    def settle(port, pid):
        clock = run.process_clock(pid)
        before = clock()
        asyncio.run(sweep(port, count))
        extra["sweep_cpu_ns"] = clock() - before
        extra["after_sweep_kib"] = run.memory(pid, "status", "VmRSS")
        # Compare quiescent samples, not a sample containing the sweep peers.
        post = run.quiet(pid, port, None)
        extra.update({f"post_{key}": value for key, value in post.items()})

    def record(row):
        held = extra.pop("traffic").held
        emit(dict(start=start, trims=count, held=held, **row, **extra))

    rows, missed = run.soak("Rattle", ROUNDS, WATCHDOG, record, resources=True,
                            traffic_factory=traffic, settle=settle)
    return missed


def verdict(row):
    if (row["served"], row["refused"], row["steady_min"], row["steady_max"]) != (
            SLOTS + 2 * run.STEADY, SLOTS, 2, 2):
        return "unequal work"
    if row["held"] != run.BUDGET or row["post_free"] != run.BUDGET:
        return "body accounting"
    if any(row["post_" + key] > row[key] for key in ("sockets", "threads")):
        return "extra quiet resources after sweep"
    if row["after_sweep_kib"] > row["ceiling_kib"]:
        return "sweep exceeded RSS plan"


def main(output):
    failed = False
    with output.open("x") as stream:
        writer = None
        for start, count in enumerate(ORDER):
            checks = []

            def emit(row):
                nonlocal writer
                if writer is None:
                    writer = csv.DictWriter(stream, row, lineterminator="\n")
                    writer.writeheader()
                writer.writerow(row)
                stream.flush()
                if problem := verdict(row):
                    checks.append(f"period {row['period']}: {problem}")

            checks.extend(trial(start, count, emit))
            print(start, count, checks, flush=True)
            failed |= bool(checks)
    return int(failed)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    raise SystemExit(main(parser.parse_args().output))
