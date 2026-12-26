"""Repeat upload waves on the same sockets before measuring quiet RSS (#257)."""
import argparse
import asyncio
from contextlib import contextmanager, ExitStack
import csv
from pathlib import Path
from time import monotonic_ns

from bench.soak import run
from bench.soak.rattle import routes
from bench.soak.rattle.retention.fixed import Fixed, ROUNDS, SLOTS
from bench.soak.rattle.retention.live import WATCHDOG
from ..burst.measure import Chunks, Tiny, compare
from ..fixed_length.measure import ClientClock
from ..report import require

ORDER = ("baseline", "held", "held", "baseline")
STREAM = ("baseline", "stream", "stream", "baseline")
WAVES = 3
PLAN = {name: (kind, ROUNDS, WATCHDOG) for name, kind in
        (("tiny", Tiny), ("chunks", Chunks), ("fixed", Fixed))}


def check_counts(_name, row):
    per_wave = 2 * SLOTS + run.STEADY
    counts = tuple(row[key] for key in ("served", "refused", "steady_min", "steady_max"))
    require(counts == (WAVES * per_wave, 0, WAVES, WAVES), "incorrect persistent workload")


async def held_bytes(peer):
    peer.writer.write(b"GET /held HTTP/1.1\r\nHost: a\r\n\r\n")
    status, head = await peer.head()
    require(status == 200 and b"connection: close" not in head, "lost control socket")
    length = int(head.split(b"content-length: ")[1].split(b"\r\n")[0])
    body = await peer.reader.readexactly(length)
    require(body.isdigit(), "held byte count")
    return int(body)


class Cohort:
    def rss(self):
        value = run.memory(self.pid, "status", "VmRSS")
        self.peak = max(self.peak, value)
        return value

    async def echo(self, peer, wave, index, *, steady):
        marker = b"?%d-%d" % (wave, index)
        start = monotonic_ns()
        await peer.get(b"/echo" + marker, marker)
        if steady:
            self.small.append((monotonic_ns() - start) / 1e9)
        self.served += 1

    async def grants(self, uploads, probe, start):
        await asyncio.gather(*(self.reserve(p) for p in uploads))
        await probe.get(b"/free", str(self.free_before).encode())
        return {}

    async def wave(self, wave, uploads, clients, probe):
        start = monotonic_ns()
        size = len(getattr(self, "payload", run.BIG))
        observations = await self.grants(uploads, probe, start)
        held = returned = -1  # The ordinary binary exposes no live payload count.
        polls = held_kib = 0
        if self.diagnostic:
            await probe.get(b"/held", b"0")
        async with asyncio.TaskGroup() as group:
            for peer in uploads:
                group.create_task(self.finish(peer))
            if self.diagnostic:
                # Reuse one control socket. It joins the eight handlers
                # at the barrier only after the independent GETs succeed.
                target = size * SLOTS
                while held != target:
                    current = await held_bytes(probe)
                    polls += 1
                    require(held <= current <= target and current % size == 0, "held bytes")
                    held = current
                    if held != target:
                        await asyncio.sleep(.005)
                await probe.get(b"/free", b"0")
                held_kib = self.rss()
            await asyncio.gather(*(self.echo(p, wave, i, steady=True)
                                   for i, p in enumerate(clients)))
            if self.diagnostic:
                await probe.get(b"/release", b"released")

        # RFC 9112 §9.3. Check a distinct successor on every upload socket
        # after receiving all eight verified lengths and checksums.
        await asyncio.gather(*(self.echo(p, wave, i + run.STEADY, steady=False)
                               for i, p in enumerate(uploads)))
        if self.diagnostic:
            returned = await held_bytes(probe)
            require(returned == 0, "handler still owns bytes")
        await probe.get(b"/free", str(run.BUDGET).encode())
        after = self.rss()
        return dict(wave=wave, size=size, grants=len(uploads), echoes=len(clients),
                    markers=len(uploads), free_before=self.free_before, free_after=run.BUDGET, held=held,
                    returned=returned, polls=polls, held_kib=held_kib, after_kib=after,
                    elapsed_ns=monotonic_ns() - start, **observations)

    async def run(self, seconds):
        peers = [run.Peer(self.port) for _ in range(SLOTS + run.STEADY + 1)]
        self.peak = 0
        try:
            async with asyncio.timeout(seconds):
                await asyncio.gather(*(p.open() for p in peers))
                writers = [p.writer for p in peers]
                for wave in range(WAVES):
                    row = await self.wave(wave, peers[:SLOTS], peers[SLOTS:-1], peers[-1])
                    same = sum(p.writer is w for p, w in zip(peers, writers, strict=True))
                    require(same == len(peers), "lost connection")
                    self.record(dict(row, same=same))
                self.completed.extend([WAVES] * run.STEADY)
        finally:
            for peer in peers:
                peer.close()


class Sample(ClientClock):
    def __init__(self):
        super().__init__(sampled=True)

    @contextmanager
    def __call__(self, pid, period, traffic):
        traffic.pid = pid
        with super().__call__(pid, period, traffic):
            yield
        self.rows[-1]["wave_peak_kib"] = traffic.peak


def prepare(work, start, build, scenario, emit):
    kind, periods, seconds = scenario

    class Persistent(Cohort, kind):
        diagnostic = build == "held"
        # A streaming callback skips the buffered request reservation.
        free_before = run.BUDGET if build == "stream" else 0

        def __init__(self, port, period):
            super().__init__(port, period)
            self.period = period

        def record(self, row):
            emit(dict(work=work, start=start, build=build, period=self.period, **row))

    return (Persistent, periods, seconds), None


def preflight(build):
    if build == "baseline":
        routes.main()
        return
    # The standard adapter check sends a single upload, which cannot
    # satisfy the diagnostic barrier. Exercise one complete period.
    # Streaming also differs from the route check in its credit policy.
    (factory, _, seconds), _ = prepare("tiny", 0, build, PLAN["tiny"], lambda row: None)
    rows, misses = run.soak("Rattle", 1, seconds, lambda row: None, resources=True,
                            traffic_factory=factory, observe=Sample())
    check_counts("tiny", rows[0])
    require(not misses, f"{build} preflight failed {misses}")


def main(baseline, variant, output, streaming=False):
    order = STREAM if streaming else ORDER
    with ExitStack() as files:
        writer = None

        def emit(row):
            nonlocal writer
            if writer is None:
                stream = files.enter_context((output / "waves.csv").open("x"))
                writer = csv.DictWriter(stream, row, lineterminator="\n")
                writer.writeheader()
            writer.writerow(row)

        return compare({"baseline": baseline, order[1]: variant}, output, order=order, work=PLAN,
                       observe=Sample, check_counts=check_counts, preflight=preflight,
                       prepare=lambda *args: prepare(*args, emit))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("variant", type=Path)
    parser.add_argument("--stream", action="store_true", help="compare streaming to ordinary buffering")
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    raise SystemExit(main(args.baseline, args.variant, args.output, args.stream))
