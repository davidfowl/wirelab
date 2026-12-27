"""Give both worker gates and shipping the same fixed sequence per socket."""
import argparse
import asyncio
from functools import partial
from pathlib import Path
import time
from unittest.mock import patch

from bench.soak import run
from bench.soak.rattle.retention.fixed import Fixed, ROUNDS, SLOTS
from ..paired_pages import capture as prior
from ..report import require
from ..worker_accept.capture import ARMS

pages = prior.pages
cold = pages.cold
PINS = {key: digest for digest, key in (line.split() for line in
        (prior.BASE / "hashes").read_text().splitlines()) if key in (*ARMS, "launch")}
REPLIES = 102
SIZES = (0, 16385, 1_000_000)


class Witness(run.Peer):
    last = False
    deferred = False

    def close(self, reset=False):
        if not self.deferred:
            super().close(reset)

    async def finish(self, status, head, wanted):
        if not self.last:
            return await super().finish(status, head, wanted)
        require(b"\r\nconnection: close\r\n" in head, "missing final close")
        # Retain the ordinary status, length and body checks. Suppress
        # only the local close until the server's EOF has been observed.
        self.deferred = True
        try:
            await super().finish(status, head, wanted)
            require(await self.reader.read(1) == b"", "missing final EOF")
        finally:
            self.deferred = False
            self.close()


class Equal(Fixed):
    async def run(self, seconds):
        self.done = 0
        self.released = asyncio.Event()
        # Even a chunked upload may reserve a full 4 MiB. Keep four
        # slots of headroom for the last owners to return their credit.
        self.permits = asyncio.Semaphore(4)
        with patch.object(run, "Peer", Witness):
            await super().run(seconds)
        require(self.done == SLOTS and self.completed == [REPLIES] * run.STEADY,
                "incomplete client")
        require(len(self.small) == 71 * run.STEADY, "echo coverage")

    async def finish(self, peer):
        await super().finish(peer)
        self.done += 1
        if self.done == SLOTS:
            self.released.set()

    async def client(self, peer, index):
        # Begin with the same two requests as Fixed. Account for this
        # lane once, after 100 requests and two on a fresh connection.
        first = time.monotonic()
        await peer.open()
        writer = peer.writer
        completed = 0
        for serial in range(REPLIES):
            if serial == 2:
                await self.released.wait()
            peer.last = serial == 99
            if serial == 100:
                redial = time.monotonic()
                await peer.open()
                require(peer.writer is not None and peer.writer is not writer, "missing redial")
                writer = peer.writer
            turn = (serial - 2 + index) % 20
            if serial == 0 or (serial >= 2 and turn < 14):
                mark = b"?%d" % index if not serial else b"?%d-%d" % (index, serial)
                start = time.monotonic() if serial else first
                if serial == 100:
                    start = redial
                await peer.get(b"/echo" + mark, mark)
                self.small.append(time.monotonic() - start)
            elif serial == 1 or turn < 17:
                size = 1_000_000 if serial == 1 else SIZES[turn-14]
                await peer.get(b"/bytes/%d" % size, run.PATTERN[:size])
            else:
                chunked = (index + (serial-2)//20) % 2 == 1
                async with self.permits:
                    await peer.upload(*run.UPLOADS[(0, 2, 3)[turn-17]], chunked)
            if peer.last:
                require(peer.writer is None, "connection survived request cap")
            else:
                require(peer.writer is writer, "steady connection replaced")
            self.served += 1
            completed += 1
        self.completed.append(completed)


PLAN = {"equal": (Equal, ROUNDS, 15)}


def counts(name, row):
    # The historical burst runner calls non-timed work 'fixed'.
    require(name == "fixed" and run.STEADY == 20 and SLOTS == 8 and ROUNDS == 3, "plan")
    require((row["served"], row["refused"], row["steady_min"], row["steady_max"],
             row["cut"], row["reset"], row["errors"]) == (2048, 8, 102, 102, 0, 0, 0),
            "equal work")


def capture(root, dest, reverse):
    prior.identify(root)
    apps = [root / key for key in ARMS]
    require(all(cold.pins("Rattle", app)[0] == PINS[app.name] for app in apps), "native build")
    dest.mkdir()
    with (patch.object(pages, "ARMS", ARMS), patch.object(cold, "PLAN", PLAN),
          patch.object(cold, "compare", partial(cold.compare, check_counts=counts))):
        return pages.compare(apps, root / "launch", "inherit", dest, reverse)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("dest", type=Path)
    parser.add_argument("--reverse", action="store_true")
    args = parser.parse_args()
    raise SystemExit(capture(args.root.resolve(), args.dest, args.reverse))
