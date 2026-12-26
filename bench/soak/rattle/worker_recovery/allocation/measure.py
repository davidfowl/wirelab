"""Isolate first-slice allocation with the ordinary owning API (#257)."""
import argparse
import asyncio
from contextlib import contextmanager, ExitStack
import csv
from pathlib import Path

from bench.soak import run
from bench.soak.rattle.retention.fixed import Fixed, SLOTS
from ..burst.measure import Chunks, compare, WORK
from ..fixed_length.measure import Echo, ClientClock
from ..resident.measure import Sample, check_counts
from ..turnover.measure import PLAN, payloads, prepare

ORDER = ("baseline", "first", "first", "baseline")


class Partial(Echo):
    """Hold eight grants across two rounds of independent requests."""

    async def finish_upload(self, peer, chunked):
        body, total = payloads()[0]
        remaining = memoryview(body)[1:]
        if chunked:
            peer.writer.write(b"%x\r\n" % len(remaining))
        peer.writer.write(remaining)
        if chunked:
            peer.writer.write(b"\r\n0\r\n\r\n")
        await peer.writer.drain()
        await peer.finish(*await peer.head(), b"%d %d" % (len(body), total))
        self.served += 1

    async def run(self, seconds):
        grants = [run.Peer(self.port) for _ in range(SLOTS)]
        refused = [run.Peer(self.port) for _ in range(SLOTS)]
        clients = [run.Peer(self.port) for _ in range(run.STEADY)]
        probe = run.Peer(self.port)
        uploads = [(peer, i % 2 == 1) for i, peer in enumerate(grants)]
        prefix = payloads()[0][0][:1]
        try:
            async with asyncio.timeout(seconds):
                await asyncio.gather(*((Chunks if chunked else Fixed).reserve(self, peer)
                                       for peer, chunked in uploads))
                await probe.get(b"/free", b"0")
                self.prefix_bytes = 0
                for peer, chunked in uploads:
                    peer.writer.write(b"1\r\n" + prefix + b"\r\n" if chunked else prefix)
                    self.prefix_bytes += len(prefix)
                await asyncio.gather(*(p.writer.drain() for p in grants))
                await asyncio.gather(*(self.refuse(p) for p in refused),
                                     *(self.client(p, i) for i, p in enumerate(clients)))
                await probe.get(b"/free", b"0")
                self.paused_kib = run.memory(self.pid, "status", "VmRSS")
                await asyncio.gather(*(self.finish_upload(*pair) for pair in uploads))
                # Order credit checks after a successor on every original socket.
                # These markers and /free queries are outside the fixed work count.
                await asyncio.gather(*(p.get(b"/echo?done-%d" % i, b"?done-%d" % i)
                                       for i, p in enumerate(grants)))
                await probe.get(b"/free", str(run.BUDGET).encode())
                self.after_kib = run.memory(self.pid, "status", "VmRSS")
        finally:
            for peer in [*grants, *refused, *clients, probe]:
                peer.close()


EXTRA = {"tiny": (Echo, *WORK["tiny"][1:]), "partial": (Partial, *WORK["fixed"][1:]),
         "mixed": WORK["mixed"]}


class ExtraClock(ClientClock):
    def __init__(self):
        super().__init__(sampled=True)

    @contextmanager
    def __call__(self, pid, period, traffic):
        traffic.pid = pid
        with super().__call__(pid, period, traffic):
            yield
        row = self.rows[-1]
        if isinstance(traffic, Partial):
            row.update(prefix_bytes=traffic.prefix_bytes, free_during=0, paused_kib=traffic.paused_kib,
                       after_kib=traffic.after_kib, wave_peak_kib=max(traffic.paused_kib, traffic.after_kib))
        else:
            row.update(prefix_bytes=0, free_during=0, paused_kib=0, after_kib=0, wave_peak_kib=row["rss_kib"])


def measure(builds, order, output, extra):
    payloads()
    if extra:
        return compare(builds, output, order=order, work=EXTRA, observe=ExtraClock)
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

        return compare(builds, output, order=order, work=PLAN, observe=Sample, check_counts=check_counts,
                       prepare=lambda *args: prepare(*args, emit))


def main(baseline, first, output, extra=False):
    return measure({"baseline": baseline, "first": first}, ORDER, output, extra)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("first", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--extra", action="store_true", help="run tiny, paused and mixed traffic")
    args = parser.parse_args()
    raise SystemExit(main(args.baseline, args.first, args.output, args.extra))
