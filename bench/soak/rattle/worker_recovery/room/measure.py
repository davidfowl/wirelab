"""Fixed-count native captures with different worker counts (#257)."""
import argparse
import asyncio
from pathlib import Path
from time import monotonic_ns
from unittest.mock import patch

from bench.soak import run
from bench.soak.rattle import routes
from ..burst.measure import trial
from ..long_run.measure import Snapshot, recorder
from ..report import require
from ..resident.measure import SLOTS, check_counts
from ..turnover.measure import PLAN, payloads, prepare
from .eight.refund import counts

# Tiny uses the same chunk framing and full grant, with a one-byte payload.
WORK = dict(PLAN, tiny=PLAN["chunks_keep"])
COUNTS = (64, SLOTS + 1)
PAIRS = [(work, n) for work in WORK for n in COUNTS]
ORDER = PAIRS + PAIRS[::-1]


def default_workers(plan):
    kind, periods, seconds = plan

    class Eight(kind):
        free_before = run.LARGEST

        async def grants(self, uploads, probe, start):
            # One worker must be available to answer the probe.
            prefix = uploads[:-1]
            await asyncio.gather(*(self.reserve(p) for p in prefix))
            prefix_ns = monotonic_ns() - start
            await probe.get(b"/free", str(self.free_before).encode())
            credit_ns = monotonic_ns() - start
            await self.reserve(uploads[-1])
            return dict(probe_grants=len(prefix), prefix_ns=prefix_ns,
                        credit_ns=credit_ns, last_grant_ns=monotonic_ns() - start)

    return Eight, periods, seconds


def schedule(paired, *, eight=False, refund=False):
    require(not refund or (eight and not paired), "refund requires one eight-worker binary")
    order = ORDER
    if eight:
        pairs = [(work, SLOTS) for work in WORK]
        order = pairs + pairs[::-1]
    for i, (work, workers) in enumerate(order):
        builds = ("baseline", "bounded") if paired else ("baseline",)
        if refund:
            builds = counts.ARMS
        # Invert comparison order for the second visit to each workload.
        for build in builds if i % 2 == 0 else reversed(builds):
            yield work, workers, build


def capture(folder, binary, bounded=None, *, eight=False, refund=False):
    require(run.WORKERS == COUNTS[0], "changed baseline")
    payloads()
    payloads(1)
    failed = False
    binaries = {"baseline": binary}
    if bounded:
        binaries["bounded"] = bounded
    order = list(schedule(bounded is not None, eight=eight, refund=refund))
    commands = {key: [str(path.absolute())] for key, path in binaries.items()}
    if refund:
        commands = {mode: [str(binary.absolute()), mode] for mode in counts.ARMS}
    folder.mkdir()
    with (patch.dict(run.SERVERS),
          (folder / "attempts.csv").open("x") as attempts,
          (folder / "samples.csv").open("x") as samples,
          (folder / "waves.csv").open("x") as waves):
        attempt, sample, wave = map(recorder, (attempts, samples, waves))
        hashes = {}
        for build, command in commands.items():
            run.SERVERS["Rattle"] = command
            hashes[build] = run.require_native()
            with patch.object(run, "WORKERS", SLOTS if eight else run.WORKERS):
                routes.main()
        require(len(set(hashes.values())) == len(binaries), "unexpected number of distinct binaries")
        for start, (work, workers, build) in enumerate(order):
            with patch.object(run, "WORKERS", workers):
                run.SERVERS["Rattle"] = commands[build]
                digest = hashes[build]
                require(run.require_native() == digest, "binary changed")
                meta = dict(work=work, build=build, start=start, workers=workers)
                plan, settle = prepare(work, start, build, WORK[work], wave)
                if eight:
                    plan = default_workers(plan)
                if work == "tiny":
                    plan[0].upload_size = 1
                observer = Snapshot()
                rows = []

                counters = {}
                if refund:
                    def settle(port, pid):
                        counters.update(asyncio.run(counts.totals(port)))

                def record(row):
                    saved = dict(**meta, **row, **observer.quiet(), **counters)
                    sample(saved)
                    rows.append(saved)

                begin = monotonic_ns()
                cpu, misses, over = trial(work, record, plan, observer, settle=settle,
                                          check_counts=check_counts)
                end = monotonic_ns()
                require(run.require_native() == digest, "binary changed during trial")
                quiet_over = any(r["quiet_rollup_kib"] > r["ceiling_kib"] for r in rows)
                attempt(dict(**meta, sha256=digest, begin_ns=begin, end_ns=end,
                             process_cpu_us=cpu, misses=len(misses),
                             over_peak=int(over), quiet_over=int(quiet_over)))
                print(start, work, workers, build, misses, "sampled peak over", over,
                      "quiet rollup over", quiet_over, flush=True)
                if refund:
                    counts.check(rows, build, work)
                failed |= bool(misses) or over or quiet_over
    return int(failed)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--bounded", type=Path)
    parser.add_argument("--eight", action="store_true", help="probe before the eighth grant on eight workers")
    parser.add_argument("--refund", action="store_true", help="compare keep and trim on one diagnostic")
    args = parser.parse_args()
    raise SystemExit(capture(args.folder, args.binary, args.bounded,
                             eight=args.eight or args.refund, refund=args.refund))
