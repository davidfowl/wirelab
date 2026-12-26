"""Short fixed-work diagnostic for #257. Preserve the turnover and RSS checks."""
import argparse
from contextlib import contextmanager
import os
from pathlib import Path
from time import monotonic_ns as now
from unittest.mock import patch

from bench.soak import run
from bench.soak.rattle.retention.fixed import Fixed, ROUNDS
from bench.soak.rattle.retention.live import WATCHDOG
from ..burst.measure import trial
from ..long_run.measure import recorder
from ..report import require
from ..resident.measure import Sample, check_counts
from ..turnover.measure import Turnover, payloads

ORDER = ("retire", "cleanup", "cleanup", "retire")
WORK = "fixed_rotate"


class Peer(run.Peer):
    async def open(self):
        if self.writer is None:
            self.connect = now()
            await super().open()
            self.opened = now()
            self.local = self.writer.get_extra_info("sockname")[1]


def instrument(start, build, wave_log, upload_log, get_log):
    class Traffic(Turnover, Fixed):
        rotate = True
        pooled = diagnostic = chunked = False

        def __init__(self, port, period):
            super().__init__(port, period)
            self.period = period
            self.gets = []

        def record(self, row):
            wave_log(dict(work=WORK, start=start, build=build, period=self.period, **row))

        async def wave(self, wave, uploads, clients, probe):
            self.current = wave
            self.lanes = {peer: i for i, peer in enumerate(uploads)}
            return await super().wave(wave, uploads, clients, probe)

        async def reserve(self, peer):
            before = now()
            await super().reserve(peer)
            upload_log(dict(start=start, period=self.period, wave=self.current,
                            lane=self.lanes[peer], port=peer.local, connect=peer.connect,
                            opened=peer.opened, reserve=before, grant=now()))

        def echo(self, peer, wave, index, *, steady):
            if not steady:
                return super().echo(peer, wave, index, steady=False)
            # Cohort.wave gathers these awaitables after scheduling the uploads.
            row = dict(start=start, period=self.period, wave=wave, lane=index,
                       port=peer.local, scheduled=now(), entered=0, submitted=0,
                       drained=0, header=0, complete=0)
            self.gets.append(row)
            return self.steady_get(peer, row)

        async def steady_get(self, peer, row):
            marker = b"?%d-%d" % (row["wave"], row["lane"])
            row["entered"] = now()
            peer.writer.write(b"GET /echo%s HTTP/1.1\r\nHost: a\r\n\r\n" % marker)
            row["submitted"] = now()
            await peer.writer.drain()
            row["drained"] = now()
            status, head = await peer.head()
            row["header"] = now()
            await peer.finish(status, head, marker)
            row["complete"] = now()
            self.small.append((row["complete"] - row["entered"]) / 1e9)
            self.served += 1

        async def run(self, seconds):
            try:
                await super().run(seconds)
            finally:
                # Retain attempts that never got a complete reply.
                for row in self.gets:
                    get_log(row)

    return Traffic


@contextmanager
def worker_log(path):
    # The driver owns stdout and checks the shutdown line. Redirect fd 2
    # before launching any threads so worker writes cannot fill a pipe.
    with path.open("xb") as log:
        saved = os.dup(2)
        try:
            os.dup2(log.fileno(), 2)
            yield
        finally:
            os.dup2(saved, 2)
            os.close(saved)


def capture(binary, folder):
    payloads()
    folder.mkdir()
    failed = False
    with (patch.dict(run.SERVERS, Rattle=[str(binary.absolute())]),
          patch.object(run, "Peer", Peer),
          (folder / "samples.csv").open("x") as samples,
          (folder / "attempts.csv").open("x") as attempts,
          (folder / "waves.csv").open("x") as waves,
          (folder / "uploads.csv").open("x") as uploads,
          (folder / "gets.csv").open("x") as gets):
        sample, attempt, *logs = map(recorder, (samples, attempts, waves, uploads, gets))
        digest = run.require_native()
        for start, build in enumerate(ORDER):
            tag = dict(work=WORK, start=start, build=build)
            plan = (instrument(start, build, *logs), ROUNDS, WATCHDOG)
            with (patch.dict(os.environ, WIRELAB_HANDOFF=build),
                  worker_log(folder / f"workers-{start}.txt")):
                cpu, misses, over = trial(WORK, lambda row: sample(dict(**tag, **row)),
                                          plan, Sample(), check_counts=check_counts)
            require(run.require_native() == digest, "changed executable")
            attempt(dict(**tag, sha256=digest, process_cpu_us=cpu,
                         misses=len(misses), over_peak=int(over)))
            print(start, build, misses, "over peak", over, flush=True)
            failed |= bool(misses or over)
    return int(failed)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("folder", type=Path)
    args = parser.parse_args()
    raise SystemExit(capture(args.binary, args.folder))
