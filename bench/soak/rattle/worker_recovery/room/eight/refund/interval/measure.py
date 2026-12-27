"""Keep one upload charged between three waves of full refunds (#257)."""
import argparse
import asyncio
from pathlib import Path
from time import monotonic_ns
from unittest.mock import patch

from bench.soak import run
from bench.soak.rattle import routes
from .....burst.measure import Chunks, trial
from .....long_run.measure import Snapshot, recorder
from .....report import require
from .....resident.measure import SLOTS, WAVES, check_counts
from .....turnover.measure import PLAN, payloads, prepare
from .. import counts

HERE = Path(__file__).parent
ARMS = ("baseline", "carry", "interval")
PLAN_BY_WORK = {kind: PLAN[kind + "_keep"] for kind in ("fixed", "chunks")}
ORDER = [(work, arm) for work in PLAN_BY_WORK for arm in (ARMS if work == "fixed" else ARMS[::-1])]
CREDIT = ((1, 7, 6, 7, 6, 7), (1, 7, 6, 7, 6, 7), (1, 7, 6, 7, 7, 8))


def missing():
    return {"trim": -1, **{f"{k}_{i}": -1 for i in range(SLOTS) for k in counts.FIELDS}}


async def checkpoint(probe, build):
    # The ordinary adapter echoes the empty query on the same probe socket.
    if build == "baseline":
        await probe.get(b"/totals", b"")
        return missing()
    probe.writer.write(b"GET /totals HTTP/1.1\r\nHost: a\r\n\r\n")
    status, head = await probe.head()
    require(status == 200 and b"connection: close" not in head, "lost counter probe")
    length = int(head.split(b"content-length: ")[1].split(b"\r\n")[0])
    return counts.parse(await probe.reader.readexactly(length))


def scenario(work, start, build, emit):
    uploads, periods, seconds = prepare(work, start, build, PLAN_BY_WORK[work], emit)[0]

    class Interval(uploads):
        def start_gets(self, group, wave, clients):
            for i, peer in enumerate(clients):
                group.create_task(self.echo(peer, wave, i, steady=True))

        async def wave(self, wave, peers, clients, probe):
            # The extra socket carries the next tiny body. Its Continue
            # belongs to this wave but its checksum belongs to the next.
            tiny_id, extra_id = (0, SLOTS - 1) if wave % 2 == 0 else (SLOTS - 1, 0)
            tiny, extra = peers[tiny_id], peers[extra_id]
            batch = peers[1:-1]
            bridge = wave + 1 < WAVES
            begin = monotonic_ns()
            marks = {}

            async def credit(index, name):
                free = CREDIT[wave][index] * run.LARGEST
                await probe.get(b"/free", str(free).encode())
                marks[name] = monotonic_ns() - begin
                marks[f"free_{index}"] = free

            async def complete(peer, i):
                await self.finish(peer)
                await self.echo(peer, wave, run.STEADY + i, steady=False)

            if wave == 0:
                await Chunks.reserve(self, tiny)
            await asyncio.gather(*(self.reserve(p) for p in batch))
            await credit(0, "initial_ns")
            async with asyncio.TaskGroup() as group:
                for i, peer in enumerate(batch, 1):
                    group.create_task(complete(peer, i))
                self.start_gets(group, wave, clients)
            await credit(1, "batch_ns")
            batch_totals = await checkpoint(probe, build)
            marks.update({f"batch_{k}": v for k, v in batch_totals.items()})
            await self.reserve(extra)
            await credit(2, "pair_ns")
            await complete(extra, extra_id)
            await credit(3, "single_ns")
            mid = self.rss()
            if bridge:
                await Chunks.reserve(self, extra)
            await credit(4, "bridge_ns")
            original = self.payload, self.total
            self.payload, self.total = payloads(1)[wave]
            try:
                await Chunks.finish(self, tiny)
            finally:
                self.payload, self.total = original
            await self.echo(tiny, wave, run.STEADY + tiny_id, steady=False)
            await credit(5, "elapsed_ns")
            after = self.rss()
            values = await checkpoint(probe, build)
            return dict(wave=wave, grants=len(batch) + 1 + (wave == 0) + bridge,
                        echoes=len(clients), markers=len(peers), size=run.LARGEST, final_size=1,
                        mid_kib=mid, after_kib=after, **marks, **values)

    return Interval, periods, seconds


def capture(folder, ordinary, carry, interval, reverse=False):
    require(run.WORKERS == 64 and SLOTS == 8 and WAVES == 3, "changed workload")
    payloads()
    payloads(1)
    commands = {"baseline": [str(ordinary.resolve())],
                "carry": [str(carry.resolve()), "trim"],
                "interval": [str(interval.resolve()), "trim"]}
    return series(folder, commands, ORDER, reverse)


def series(folder, commands, order, reverse):
    folder.mkdir()
    with (patch.dict(run.SERVERS), patch.object(run, "WORKERS", SLOTS),
          (folder / "attempts.csv").open("x") as attempts,
          (folder / "samples.csv").open("x") as samples,
          (folder / "waves.csv").open("x") as waves):
        attempt, sample, wave = map(recorder, (attempts, samples, waves))
        hashes = {}
        for build, command in commands.items():
            run.SERVERS["Rattle"] = command
            hashes[build] = run.require_native()
            routes.main()
        require(len(set(hashes.values())) == len(commands), "build identity")
        failed = False
        for start, (work, build) in enumerate(order[::-1] if reverse else order):
            run.SERVERS["Rattle"] = commands[build]
            require(run.require_native() == hashes[build], "binary changed")
            meta = dict(work=work, start=start, build=build, workers=SLOTS)
            observer = Snapshot()
            rows = []
            counters = missing()

            def totals(port, pid):
                counters.update(asyncio.run(counts.totals(port)))

            def record(row):
                saved = dict(**meta, **row, **observer.quiet(), **counters)
                sample(saved)
                rows.append(saved)

            plan = scenario(work, start, build, wave)
            begin = monotonic_ns()
            cpu, misses, over = trial(work, record, plan, observer, check_counts=check_counts,
                                      settle=None if build == "baseline" else totals)
            end = monotonic_ns()
            require(run.require_native() == hashes[build], "binary changed during trial")
            rollup = any(r["quiet_rollup_kib"] > r["ceiling_kib"] for r in rows)
            attempt(dict(**meta, sha256=hashes[build], begin_ns=begin, end_ns=end,
                         process_cpu_us=cpu, misses=len(misses), over_peak=int(over), quiet_over=int(rollup)))
            print(start, work, build, misses, over, rollup, flush=True)
            failed |= bool(misses) or over or rollup
    return int(failed)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ordinary", type=Path)
    parser.add_argument("carry", type=Path)
    parser.add_argument("interval", type=Path)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--reverse", action="store_true")
    args = parser.parse_args()
    raise SystemExit(capture(args.folder, args.ordinary, args.carry, args.interval, args.reverse))
