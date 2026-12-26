"""Overlapping upload grants with opposite final refund orders (#257)."""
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
from ..carry import policy

HERE = Path(__file__).parent
ARMS = ("baseline", *counts.ARMS)
PLAN_BY_WORK = {f"{kind}_{last}": PLAN[kind + "_keep"]
                for kind in ("fixed", "chunks") for last in ("full", "tiny")}
ORDER = [(work, arm) for i, work in enumerate(PLAN_BY_WORK)
         for arm in (ARMS if i % 2 == 0 else ARMS[::-1])]
CREDIT = (1, 7, 6, 7, 8)


def schedule(reverse=False, carry=False):
    for work, arm in reversed(ORDER) if reverse else ORDER:
        yield work, "last" if carry and arm == "baseline" else arm


def scenario(work, start, build, emit):
    uploads, periods, seconds = prepare(work, start, build, PLAN_BY_WORK[work], emit)[0]

    class Overlap(uploads):
        async def wave(self, wave, peers, clients, probe):
            tiny, *batch, extra = peers
            begin = monotonic_ns()
            marks = {}

            async def credit(index, name):
                free = CREDIT[index] * run.LARGEST
                await probe.get(b"/free", str(free).encode())
                marks[name] = monotonic_ns() - begin
                marks[f"free_{index}"] = free

            async def complete(peer, i):
                if peer is tiny:
                    self.payload, self.total = payloads(1)[wave]
                    try:
                        await Chunks.finish(self, peer)
                    finally:
                        self.payload, self.total = payloads()[wave]
                else:
                    await self.finish(peer)
                await self.echo(peer, wave, run.STEADY + i, steady=False)

            await Chunks.reserve(self, tiny)
            await asyncio.gather(*(self.reserve(p) for p in batch))
            await credit(0, "initial_ns")
            async with asyncio.TaskGroup() as group:
                for i, peer in enumerate(batch, 1):
                    group.create_task(complete(peer, i))
                for i, peer in enumerate(clients):
                    group.create_task(self.echo(peer, wave, i, steady=True))
            await credit(1, "batch_ns")
            await self.reserve(extra)
            await credit(2, "pair_ns")
            pair = [(tiny, 0), (extra, SLOTS - 1)]
            if work.endswith("_tiny"):
                pair.reverse()
            await complete(*pair[0])
            await credit(3, "single_ns")
            await complete(*pair[1])
            await credit(4, "elapsed_ns")
            return dict(wave=wave, grants=len(peers), echoes=len(clients), markers=len(peers),
                        size=run.LARGEST, final_size=1 if pair[1][0] is tiny else run.LARGEST,
                        after_kib=self.rss(), **marks)

    return Overlap, periods, seconds


def capture(folder, ordinary, diagnostic, reverse=False, *, carry=False):
    require(run.WORKERS == 64 and SLOTS == 8 and WAVES == 3, "changed workload")
    payloads()
    payloads(1)
    reference = "last" if carry else "baseline"
    commands = {reference: [str(ordinary.resolve()), *(["trim"] if carry else [])],
                **{mode: [str(diagnostic.resolve()), mode] for mode in counts.ARMS}}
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
            if carry and build == "trim":
                policy.preflight()
            else:
                routes.main()
        require(hashes[reference] != hashes["keep"] == hashes["trim"], "build identity")
        failed = False
        for start, (work, build) in enumerate(schedule(reverse, carry)):
            run.SERVERS["Rattle"] = commands[build]
            require(run.require_native() == hashes[build], "binary changed")
            meta = dict(work=work, start=start, build=build, workers=SLOTS)
            plan = scenario(work, start, build, wave)
            observer = Snapshot()
            rows = []
            counters = {"trim": -1, **{f"{k}_{i}": -1 for i in range(SLOTS) for k in counts.FIELDS}}

            def totals(port, pid):
                counters.update(asyncio.run(counts.totals(port)))

            def record(row):
                saved = dict(**meta, **row, **observer.quiet(), **counters)
                sample(saved)
                rows.append(saved)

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
    parser.add_argument("ordinary", type=Path, help="ordinary executable or prior refund diagnostic with --carry")
    parser.add_argument("diagnostic", type=Path)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--reverse", action="store_true")
    parser.add_argument("--carry", action="store_true", help="compare last-body cleanup with the packed balance")
    args = parser.parse_args()
    raise SystemExit(capture(args.folder, args.ordinary, args.diagnostic, args.reverse, carry=args.carry))
