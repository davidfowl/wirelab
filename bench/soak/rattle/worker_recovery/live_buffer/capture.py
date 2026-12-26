"""A fixed number of near-complete uploads. No time-selected traffic."""
import argparse
import asyncio
from contextlib import ExitStack
from pathlib import Path
from time import monotonic_ns as now
from unittest.mock import patch

from bench.soak import run
from bench.soak.rattle.retention.fixed import ROUNDS, SLOTS
from bench.soak.rattle.retention.live import WATCHDOG
from ..burst.measure import trial
from ..burst.observer import _read
from ..handoff.capture import Peer, WORK, instrument
from ..long_run.measure import recorder
from ..report import require
from ..resident.measure import Sample, check_counts
from ..turnover.measure import payloads

ORDER = ("control", "live", "free", "free", "live", "control")
FIELDS = "trim count capacity credit begin end after slots left".split()


async def query(peer, path):
    peer.writer.write(b"GET /" + path + b" HTTP/1.1\r\nHost: a\r\n\r\n")
    status, head = await peer.head()
    require(status == 200 and b"connection: close" not in head, "probe reply")
    size = int(head.split(b"content-length: ")[1].split(b"\r\n")[0])
    values = (await peer.reader.readexactly(size)).split()
    require(values and all(v.isdigit() for v in values), "probe counters")
    return list(map(int, values))


def check_probe(row, build, live, size=run.LARGEST):
    count = SLOTS if live else 0
    credit = run.BUDGET - count * size
    require(row["count"] == row["after"] == count, "paused workers")
    require(row["credit"] == row["left"] == credit, "wrong credit")
    require(row["trim"] == int(build == ("live" if live else "free")), "wrong release")
    require(row["capacity"] == row["slots"] and
            (row["capacity"] >= SLOTS * (size - 1) if live else row["capacity"] == 0),
            "vector capacity")
    require(0 < row["sent"] <= row["begin"] <= row["end"] <= row["received"], "probe clocks")


def factory(start, build, waves, uploads, gets, probes, *, size=run.LARGEST):
    class Traffic(instrument(start, build, waves, uploads, gets)):
        upload_size = size

        async def inspect(self, probe, live):
            proc = Path("/proc") / str(self.pid) / "smaps_rollup"
            before, = _read(proc, b"Rss")
            trim = build == ("live" if live else "free")
            sent = now()
            reply = await query(probe, b"trim" if trim else b"noop")
            received = now()
            after, = _read(proc, b"Rss")
            row = dict(start=start, period=self.period, wave=self.current, live=int(live),
                       port=probe.local, before_kib=before, after_kib=after,
                       sent=sent, received=received, **dict(zip(FIELDS, reply, strict=True)))
            probes(row)
            check_probe(row, build, live, size)
            return max(before, after)

        async def wave(self, wave, uploads, clients, probe):
            begin = now()
            self.current = wave
            self.lanes = {peer: i for i, peer in enumerate(uploads)}
            await asyncio.gather(*(self.reserve(peer) for peer in uploads))
            remaining = run.BUDGET - SLOTS * size
            await probe.get(b"/free", str(remaining).encode())
            await probe.get(b"/paused", b"0")
            prefix = memoryview(self.payload)[:-1]
            for peer in uploads:
                peer.writer.write(prefix)
            await asyncio.gather(*(peer.writer.drain() for peer in uploads))

            # drain() can complete before the origin copies a single byte.
            count = 0
            polls = 0
            while count < SLOTS:
                seen, = await query(probe, b"paused")
                require(count <= seen <= SLOTS, "prefix counter went backwards")
                count = seen
                polls += 1
                if count < SLOTS:
                    await asyncio.sleep(.01)
            confirmed = now()
            await asyncio.gather(*(self.echo(peer, wave, i, steady=True)
                                   for i, peer in enumerate(clients)))
            high = await self.inspect(probe, True)
            tails = now()
            for peer in uploads:
                peer.writer.write(self.payload[-1:])
            await asyncio.gather(*(peer.writer.drain() for peer in uploads))
            await asyncio.gather(*(self.reply(peer) for peer in uploads))
            checked = now()
            await asyncio.gather(*(self.echo(peer, wave, run.STEADY + i, steady=False)
                                   for i, peer in enumerate(uploads)))
            await probe.get(b"/free", str(run.BUDGET).encode())
            restored = now()
            high = max(high, await self.inspect(probe, False))
            self.peak = max(self.peak, high)
            return dict(wave=wave, size=len(self.payload), grants=len(uploads), echoes=len(clients),
                        markers=len(uploads), free_before=remaining, free_after=run.BUDGET,
                        polls=polls, count=count, begin=begin, confirmed=confirmed, tails=tails,
                        checked=checked, restored=restored, high_kib=high, finish=now())

        async def reply(self, peer):
            await peer.finish(*await peer.head(), b"%d %d" % (len(self.payload), self.total))
            self.served += 1

    return Traffic


def series(binary, folder, files, *, size=run.LARGEST):
    """Return a callable that records one fresh process at a time."""
    folder.mkdir()

    def log(name):
        return recorder(files.enter_context((folder / (name + ".csv")).open("x")))

    sample, attempt = log("samples"), log("attempts")
    logs = [log(name) for name in ("waves", "uploads", "gets", "probes")]
    command = [str(binary.absolute())]
    with patch.dict(run.SERVERS, Rattle=command):
        digest = run.require_native()

    def record(start):
        build = ORDER[start]
        tag = dict(work=WORK, start=start, build=build)
        plan = (factory(start, build, *logs, size=size), ROUNDS, WATCHDOG)
        with patch.dict(run.SERVERS, Rattle=command), patch.object(run, "Peer", Peer):
            require(run.require_native() == digest, "changed executable")
            cpu, misses, over = trial(WORK, lambda row: sample(dict(**tag, **row)),
                                      plan, Sample(), check_counts=check_counts)
            require(run.require_native() == digest, "changed executable")
        attempt(dict(**tag, sha256=digest, process_cpu_us=cpu,
                     misses=len(misses), over_peak=int(over)))
        print(folder.name, start, build, misses, "over peak", over, flush=True)
        return bool(misses or over)

    return digest, record


def capture(binary, folder):
    payloads()
    failed = False
    with ExitStack() as files:
        _, record = series(binary, folder, files)
        for start in range(len(ORDER)):
            failed |= record(start)
    return int(failed)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("folder", type=Path)
    args = parser.parse_args()
    raise SystemExit(capture(args.binary, args.folder))
