"""Attach same-request clocks to the original eight-worker interval workload."""
import argparse
import asyncio
from contextlib import nullcontext
import csv
import os
from pathlib import Path
from time import monotonic_ns
from unittest.mock import patch

from bench.soak import run
from . import isolated
from ..handoff.capture import worker_log
from ..idle_return import wake
from ..pairs import plan
from ..report import require
from ..room.eight.refund.interval import measure, listener

ARMS = ("ordinary", "guard")
CLIENT = ("period", "wave", "lane", "scheduled", "entered", "submitted", "header", "complete")


def instrument(base, records, yield_uploads):
    class Timed(base):
        # Create the record now, before the task group schedules the coroutine.
        def echo(self, peer, wave, index, *, steady):
            ordinal = self.period * measure.WAVES + wave
            if not steady:
                return super().echo(peer, ordinal, index, steady=False)
            row = dict(period=self.period, wave=wave, lane=index, scheduled=monotonic_ns())
            records.append(row)
            return self.timed_get(peer, b"?%d-%d" % (ordinal, index), row)

        async def timed_get(self, peer, marker, row):
            await isolated.get(peer, marker, row, self.wrote if yield_uploads else None)
            self.small.append((row["complete"] - row["entered"]) / 1e9)
            self.served += 1

    if not yield_uploads:
        return Timed

    class YieldUploads(Timed):
        def wrote(self):
            self.written += 1

        async def wave(self, wave, peers, clients, probe):
            self.batch = set(peers[1:-1])
            self.written = 0
            return await super().wave(wave, peers, clients, probe)

        async def finish(self, peer):
            if peer in self.batch:
                # These six bodies were granted before the task group began.
                await asyncio.sleep(0)
                require(self.written == run.STEADY, "GETs did not write first")
            return await super().finish(peer)

    return YieldUploads


def series(folder, binary, arm, reverse, mode):
    original = measure.trial

    def trial(work, record, scenario, *args, **kwargs):
        base, periods, seconds = scenario
        rows = []
        timed = instrument(base, rows, mode == "yield-uploads")
        driver = (isolated.driver(timed, rows, folder, work, mode)
                  if mode in ("separate", "late", "held") else nullcontext(timed))
        try:
            with driver as traffic, worker_log(folder / f"{work}-server.txt"):
                return original(work, record, (traffic, periods, seconds), *args, **kwargs)
        finally:
            # Keep incomplete records on failure. No client log writes in a wave.
            with (folder / f"{work}-client.csv").open("x") as stream:
                writer = csv.DictWriter(stream, CLIENT, lineterminator="\n")
                writer.writeheader()
                writer.writerows(rows)

    with (patch.dict(os.environ, WIRELAB_PROGRESS=arm), patch.object(measure, "trial", trial)):
        result = listener.series(folder, {"baseline": [str(binary.resolve())]}, listener.ORDER, reverse)
    (folder / "status").write_text(f"{result}\n")
    return result


def capture(folder, binary, mode=None):
    require(run.WORKERS == 64 and measure.SLOTS == 8 and measure.WAVES == 3, "workload")
    measure.payloads()
    measure.payloads(1)
    folder.mkdir()
    status = 0
    for pair, arm, reverse in plan(ARMS):
        print(pair, arm, flush=True)
        status |= series(folder / f"{pair}-{arm}", binary, arm, reverse, mode)
    return status


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    order = parser.add_mutually_exclusive_group()
    for mode, help_text in (
        ("separate", "run GETs in a separate process"),
        ("late", "signal GET process after six upload starts"),
        ("held", "hold back the last payload byte until all GETs finish"),
        ("yield-uploads", "send the 20 GETs before the batch bodies"),
    ):
        order.add_argument("--" + mode, action="store_const", dest="mode", const=mode, help=help_text)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--trace", type=Path, help="instrumented native soak executable")
    group.add_argument("--single", nargs=2, type=Path, metavar=("ORDINARY", "GUARD"))
    args = parser.parse_args()
    if args.single:
        if args.mode:
            parser.error("changing GET scheduling requires --trace")
        with args.output.open("x") as stream:
            wake.capture(dict(zip(ARMS, args.single, strict=True)), ARMS, output=stream)
    else:
        raise SystemExit(capture(args.output, args.trace, args.mode))
