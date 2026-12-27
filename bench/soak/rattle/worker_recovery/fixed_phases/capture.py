"""Keep fixed work and separate the eight checksummed uploads from later GETs."""
import argparse
import asyncio
import json
from pathlib import Path
from time import monotonic_ns
from unittest.mock import patch

from bench.soak import run
from bench.soak.rattle.retention.fixed import Fixed, SLOTS
from ..cold_get.capture import roster
from ..fixed_length.measure import scheduler
from ..report import read, require
from ..stage_pages import capture as previous

HERE = Path(__file__).parent
PLAN = previous.paired.pages.cold.PLAN["fixed"]


class Separated(Fixed):
    async def run(self, seconds):
        self.ready = asyncio.Event()
        self.clock = run.process_clock(self.pid)
        self.start = self.stamp()
        await super().run(seconds)
        require(self.ready.is_set() and len(self.completed) == run.STEADY, "incomplete split")
        self.observe("end")

    def stamp(self):
        return monotonic_ns(), self.clock(), *scheduler()

    async def finish(self, peer):
        await super().finish(peer)
        if self.served == SLOTS:
            require(not self.completed and self.refused == SLOTS, "upload coverage")
            self.observe("uploads")
            self.ready.set()

    async def client(self, peer, index):
        await self.ready.wait()
        await super().client(peer, index)


class Cuts:
    """Compare live task identities with the quiet observer. Archive counters only."""

    def __init__(self, stream):
        self.stream = stream
        self.pending = None
        self.high = []

    def factory(self, port, period):
        traffic = Separated(port, period)

        def observe(phase):
            elapsed, server, driver, queued = [x - y for x, y in
                                                zip(traffic.stamp(), traffic.start, strict=True)]
            begin = monotonic_ns()
            pid = traffic.pid
            rss = run.memory(pid, "smaps_rollup", "Rss")
            tasks = roster(pid)
            if phase == "uploads":
                self.high.append(rss)
            else:
                self.high[-1] = max(self.high[-1], rss)
            identity = pid, tuple(tasks), period
            require(self.pending == (identity if phase == "end" else None), "changed task order")
            self.pending = identity
            row = dict(period=period, phase=phase, served=traffic.served, refused=traffic.refused,
                       wall_ns=elapsed, server_ns=server, driver_ns=driver, queued_ns=queued,
                       rss_kib=rss, tasks=list(tasks.values()), scan_ns=monotonic_ns() - begin)
            print(json.dumps(row, separators=(",", ":")), file=self.stream, flush=True)
        traffic.observe = observe
        return traffic

    def bind(self, measure):
        def factory(log):
            quiet = measure(log)

            def check(pid):
                tasks = quiet(pid)
                require(self.pending and self.pending[:2] == (pid, tuple(tasks)), "unpaired cut")
                self.pending = None
                return tasks
            return check
        return factory


def capture(root, dest, reverse):
    name = "review" if reverse else "first"
    failed = 0
    for schedule in (("split", "joint") if reverse else ("joint", "split")):
        parent = dest / schedule
        parent.mkdir(exist_ok=True)
        cold = previous.paired.pages.cold
        if schedule == "joint":
            with patch.object(cold, "PLAN", {"fixed": PLAN}):
                failed |= previous.capture(root, parent / name, reverse)
        else:
            reader = previous.previous
            with (parent / f"{name}-cuts.jsonl").open("x") as stream:
                cuts = Cuts(stream)
                plan = {"fixed": (cuts.factory, *PLAN[1:])}
                with patch.object(cold, "PLAN", plan), patch.object(reader, "measure", cuts.bind(reader.measure)):
                    failed |= previous.capture(root, parent / name, reverse)
                require(cuts.pending is None, "unpaired final cut")
                modes = previous.paired.pages.MODES
                ceilings = [row["ceiling_kib"] for mode in (modes[::-1] if reverse else modes)
                            for row in read(parent / name / mode / "work", "samples.csv")]
                failed |= int(any(h > c for h, c in zip(cuts.high, ceilings, strict=True)))
    return failed


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("dest", type=Path)
    parser.add_argument("--reverse", action="store_true")
    args = parser.parse_args()
    raise SystemExit(capture(args.root.resolve(), args.dest, args.reverse))
