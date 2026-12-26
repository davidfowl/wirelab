"""Match native traffic and count workers handling admitted heads (#257)."""
import argparse
import asyncio
import csv
from contextlib import ExitStack, contextmanager
from pathlib import Path
from time import monotonic_ns, process_time_ns

from bench.library import memory
from bench.soak import run
from ..burst.measure import compare
from ..fixed_length.measure import ClientClock
from ..pool.measure import PLAN as PREVIOUS, SMALL

ORDER = ("baseline", "visits", "visits", "baseline")
PLAN = {"empty": SMALL["empty"], "primed": SMALL["empty"],
        "reconnect": PREVIOUS["reconnect"], "mixed": PREVIOUS["mixed"]}
PAIRED = {"reuse": PLAN["empty"], "primed": PLAN["empty"]}
# A graceful listener has one worker more than its connection capacity.
COUNT = run.WORKERS + 1
PRIME = 2 * COUNT


class Window(ClientClock):
    def __init__(self):
        super().__init__(sampled=True)

    @contextmanager
    def __call__(self, pid, period, traffic):
        initial = memory(pid, "status", "VmRSS")
        with super().__call__(pid, period, traffic):
            yield
        self.rows[-1].update(initial_kib=initial, setup_ns=traffic.setup_ns,
                             setup_cpu_ns=traffic.setup_cpu_ns)


async def query(port, path):
    peer = run.Peer(port)
    try:
        await peer.open()
        peer.writer.write(b"GET %s HTTP/1.1\r\nHost: a\r\nConnection: close\r\n\r\n" % path)
        status, head = await peer.head()
        if status != 200 or b"connection: close\r\n" not in head:
            raise ValueError("unexpected diagnostic response")
        size = int(head.split(b"content-length: ")[1].split(b"\r\n")[0])
        body = await peer.reader.readexactly(size)
        if await peer.reader.read(1):
            raise ValueError("extra diagnostic data")
        return body
    finally:
        peer.close()


async def repeat(port):
    # Two independent sockets keep each group below the 100-request limit.
    for _ in range(2):
        peer = run.Peer(port)
        try:
            await peer.open()
            original = peer.writer
            for _ in range(COUNT):
                await peer.get(b"/free", str(run.BUDGET).encode())
                if peer.writer is not original:
                    raise ValueError("setup replaced the connection")
        finally:
            peer.close()


def prepare(writer, work, start, build, scenario):
    factory, periods, seconds = scenario

    async def snapshot(port, period):
        body = await query(port, b"/settle?workers")
        if build == "baseline":
            if body != b"?workers":
                raise ValueError("ordinary echo changed")
            return
        values = body.split()
        if len(values) != 2 * COUNT or not all(v.isdigit() for v in values):
            raise ValueError("invalid worker counters")
        for column, kind in enumerate(("traffic", "probes")):
            writer.writerow([work, start, period, kind, *map(int, values[column::2])])

    async def setup(port):
        if work == "primed":
            for _ in range(PRIME):
                if await query(port, b"/free") != str(run.BUDGET).encode():
                    raise ValueError("credit unavailable before traffic")
        elif work == "reuse":
            await repeat(port)
        await snapshot(port, -1)

    def create(port, period):
        wave = factory(port, period)
        wave.setup_ns = wave.setup_cpu_ns = 0
        if period == 0:
            begin, cpu = monotonic_ns(), process_time_ns()
            asyncio.run(setup(port))
            wave.setup_ns = monotonic_ns() - begin
            wave.setup_cpu_ns = process_time_ns() - cpu
        return wave

    def settle(port, pid):
        nonlocal index
        asyncio.run(snapshot(port, index))
        index += 1

    index = 0
    return (create, periods, seconds), settle


def main(baseline, visits, out, plan=PLAN):
    with ExitStack() as files:
        writer = None

        def begin(*args):
            nonlocal writer
            if writer is None:
                stream = files.enter_context((out / "visits.csv").open("x"))
                writer = csv.writer(stream, lineterminator="\n")
                writer.writerow(["work", "start", "period", "kind", *(f"w{i}" for i in range(COUNT))])
            return prepare(writer, *args)

        return compare({"baseline": baseline, "visits": visits}, out, order=ORDER,
                       observe=Window, work=plan, prepare=begin)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("visits", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--paired", action="store_true", help="compare equal setup work on 2 or 130 sockets")
    args = parser.parse_args()
    raise SystemExit(main(args.baseline, args.visits, args.output, PAIRED if args.paired else PLAN))
