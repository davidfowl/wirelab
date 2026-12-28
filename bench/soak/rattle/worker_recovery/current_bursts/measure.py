"""Time each small GET on the existing 4 MiB upload turnover workload."""
from argparse import ArgumentParser
from pathlib import Path
from time import monotonic_ns
from unittest.mock import patch

from bench.soak import run
from ..long_run import measure
from ..turnover import measure as turnover
from ..report import require

# Reverse order in the second pair. Eight upload sockets turn over between
# waves, while twenty GET clients and the control stay connected.
SCHEDULE = tuple((kind + "_rotate", "baseline") for kind in ("fixed", "chunks", "chunks", "fixed"))


class Timed(turnover.Turnover):
    async def grants(self, uploads, probe, start):
        row = await super().grants(uploads, probe, start)
        # Mark eligibility before asyncio schedules the uploads and GETs.
        # Capture the twenty write offsets relative to this one instant.
        self.due = monotonic_ns()
        self.clocks = {}
        self.uploads = []
        return dict(row, grant_ns=self.due - start)

    async def finish(self, peer):
        await super().finish(peer)
        self.uploads.append(monotonic_ns() - self.due)

    async def echo(self, peer, wave, index, *, steady):
        if not steady:
            return await super().echo(peer, wave, index, steady=False)
        marker = b"?%d-%d" % (wave, index)
        require(peer.writer is not None and index not in self.clocks, "missing or duplicate client")
        begin = monotonic_ns()
        await peer.get(b"/echo" + marker, marker)
        done = monotonic_ns()
        self.clocks[index] = begin - self.due, done - begin
        self.small.append((done - begin) / 1e9)
        self.served += 1

    async def wave(self, *args):
        result = await super().wave(*args)
        require(set(self.clocks) == set(range(run.STEADY)), "missing GET")
        require(len(self.uploads) == turnover.SLOTS, "missing upload reply")
        result.update(first_upload_ns=min(self.uploads), last_upload_ns=max(self.uploads))
        # Store clocks in marker order, regardless of reply order.
        for index in range(run.STEADY):
            result[f"wait_{index}"], result[f"exchange_{index}"] = self.clocks[index]
        return result


def capture(binary, destination):
    with patch.object(turnover, "Turnover", Timed):
        return measure.measure({"baseline": binary}, SCHEDULE, destination)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    raise SystemExit(capture(args.binary, args.destination))
