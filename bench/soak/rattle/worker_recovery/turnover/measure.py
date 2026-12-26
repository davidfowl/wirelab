"""Compare two idle vectors against ordinary ownership as upload sockets turn over."""
import argparse
import asyncio
from contextlib import ExitStack
import csv
from functools import lru_cache
from pathlib import Path

from bench.soak import run
from bench.soak.rattle import routes
from bench.soak.rattle.retention.fixed import Fixed, ROUNDS, SLOTS
from bench.soak.rattle.retention.live import WATCHDOG
from ..burst.measure import Chunks, compare
from ..resident.measure import Cohort, Sample, WAVES, check_counts
from ..report import require

CAP = 2
ORDER = ("baseline", "pool", "pool", "baseline")
CONTROL = ("zero", "pool", "pool", "zero")
GATED = ("held", "pooled", "pooled", "held")
PLAN = {f"{framing}_{mode}": (kind, ROUNDS, WATCHDOG)
        for framing, kind in (("fixed", Fixed), ("chunks", Chunks))
        for mode in ("keep", "rotate")}


def payloads(size=run.LARGEST):
    return _payloads(size)


@lru_cache(maxsize=2)
def _payloads(size):
    # A checksum reset can escape an all-zero benchmark (#257, resident/Fold.lean).
    # Prepare each pattern before starting any server. Change it between waves.
    pattern = run.PATTERN * 2
    bodies = [pattern[i:i + size] for i in range(1, WAVES + 1)]
    require(all(len(b) == size for b in bodies), "short pattern")
    sums = [run.checksum(b) for b in bodies]
    require(len(set(sums)) == WAVES and 0 not in sums, "indistinct sums")
    return tuple(zip(bodies, sums, strict=True))


async def counts(probe, pooled):
    # The ordinary adapter echoes the empty query. Both see the same requests.
    if not pooled:
        await probe.get(b"/pool", b"")
        return -1, -1
    probe.writer.write(b"GET /pool HTTP/1.1\r\nHost: a\r\n\r\n")
    status, head = await probe.head()
    require(status == 200 and b"connection: close" not in head, "pool response")
    length = int(head.split(b"content-length: ")[1].split(b"\r\n")[0])
    idle, hits = (await probe.reader.readexactly(length)).split()
    require(idle.isdigit() and hits.isdigit(), "pool counts")
    return int(idle), int(hits)


async def replace(peer):
    # Close only after the checked successor. Require EOF from the old
    # connection before opening another one in its place.
    previous = peer.writer
    previous.write_eof()
    require(not await peer.reader.read(1), "unexpected bytes at EOF")
    peer.close()
    await previous.wait_closed()
    await peer.open()
    require(peer.writer is not previous, "expected a new connection")


class Turnover(Cohort):
    free_before = 0

    async def finish(self, peer):
        if self.chunked:
            return await Chunks.finish(self, peer)
        peer.writer.write(self.payload)
        await peer.writer.drain()
        await peer.finish(*await peer.head(), b"%d %d" % (len(self.payload), self.total))
        self.served += 1

    async def run(self, seconds):
        peers = [run.Peer(self.port) for _ in range(SLOTS + run.STEADY + 1)]
        uploads, others = peers[:SLOTS], peers[SLOTS:]
        self.peak = 0
        try:
            async with asyncio.timeout(seconds):
                await asyncio.gather(*(p.open() for p in peers))
                first = [p.writer for p in others]
                previous = [p.writer for p in uploads]
                for wave, (self.payload, self.total) in enumerate(payloads(self.upload_size)):
                    rotate = self.rotate and wave > 0
                    if rotate:
                        await asyncio.gather(*(replace(p) for p in uploads))
                    writers = [p.writer for p in peers]
                    changed = sum(a is not b for a, b in zip(previous, writers[:SLOTS], strict=True))
                    require(changed == (SLOTS if rotate else 0), "wrong upload turnover")
                    previous = writers[:SLOTS]
                    row = await self.wave(wave, uploads, others[:-1], others[-1])
                    idle, hits = await counts(others[-1], self.pooled)
                    stable = sum(p.writer is w for p, w in zip(others, first, strict=True))
                    same = sum(p.writer is w for p, w in zip(peers, writers, strict=True))
                    require(stable == len(others) and same == len(peers), "lost client")
                    self.record(dict(row, same=same, stable=stable, replaced=changed, idle=idle, hits=hits))
                self.completed.extend([WAVES] * run.STEADY)
        finally:
            for peer in peers:
                peer.close()


def prepare(work, start, build, scenario, emit):
    kind, periods, seconds = scenario

    class Uploads(Turnover, kind):
        chunked = kind is Chunks
        rotate = work.endswith("_rotate")
        pooled = build in ("pool", "pooled", "zero")
        diagnostic = build in ("held", "pooled")

        def __init__(self, port, period):
            super().__init__(port, period)
            self.period = period

        def record(self, row):
            emit(dict(work=work, start=start, build=build, period=self.period, **row))

    return (Uploads, periods, seconds), None


def preflight(build):
    if build in ("pool", "baseline", "zero"):
        routes.main()
        return
    # A single caller cannot satisfy the eight-handler rendezvous.
    work = "fixed_rotate"
    (factory, _, seconds), _ = prepare(work, 0, build, PLAN[work], lambda row: None)
    rows, misses = run.soak("Rattle", 1, seconds, lambda row: None, resources=True,
                            traffic_factory=factory, observe=Sample())
    check_counts(work, rows[0])
    require(not misses, f"{build} preflight failed {misses}")


def main(baseline, pool, output, held=False, control=False):
    payloads()
    order = CONTROL if control else GATED if held else ORDER
    with ExitStack() as files:
        writer = stream = None

        def emit(row):
            nonlocal writer, stream
            if writer is None:
                stream = files.enter_context((output / "waves.csv").open("x"))
                writer = csv.DictWriter(stream, row, lineterminator="\n")
                writer.writeheader()
            writer.writerow(row)
            stream.flush()

        return compare({order[0]: baseline, order[1]: pool}, output, order=order, work=PLAN,
                       observe=Sample, check_counts=check_counts, preflight=preflight,
                       prepare=lambda *args: prepare(*args, emit))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("pool", type=Path)
    parser.add_argument("output", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--control", action="store_true", help="compare zero and two idle slots")
    mode.add_argument("--held", action="store_true", help="use both diagnostic adapters")
    args = parser.parse_args()
    raise SystemExit(main(args.baseline, args.pool, args.output, args.held, args.control))
