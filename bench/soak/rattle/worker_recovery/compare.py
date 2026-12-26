"""Compare native graceful listener cleanup with the same public handler (#257)."""
import argparse
import asyncio
import csv
from pathlib import Path
import resource
import time

from bench.soak import run
from bench.soak.rattle import routes
from bench.soak.rattle.retention.fixed import Fixed, ROUNDS, SLOTS

ORDER = ("baseline", "retire", "retire", "baseline")
REQUESTS = 16


class Small(run.Traffic):
    reconnect = False

    async def client(self, index):
        peer = run.Peer(self.port)
        try:
            for serial in range(REQUESTS):
                marker = b"?%d-%d" % (index, serial)
                previous = peer.writer
                start = time.monotonic()
                await peer.get(b"/echo" + marker, marker)
                self.small.append(time.monotonic() - start)
                if peer.writer is None or (previous and peer.writer is not previous):
                    raise AssertionError("unexpected connection replacement")
                self.served += 1
                if self.reconnect:
                    peer.close()
            self.completed.append(REQUESTS)
        finally:
            peer.close()

    async def run(self, seconds):
        async with asyncio.timeout(seconds):
            async with asyncio.TaskGroup() as group:
                for index in range(run.STEADY):
                    group.create_task(self.client(index))


class Reconnect(Small):
    reconnect = True


# Fixed and small workloads are count-driven. Their time limit is a watchdog.
WORKLOADS = {
    "mixed": (run.Traffic, 2, 5),
    "fixed": (Fixed, ROUNDS, 15),
    "reuse": (Small, 1, 15),
    "reconnect": (Reconnect, 1, 15),
}


def check_work(name, row):
    if name == "mixed":
        return
    if name == "fixed":
        expected = (2 * run.STEADY + SLOTS, SLOTS, 2, 2)
    else:
        expected = (run.STEADY * REQUESTS, 0, REQUESTS, REQUESTS)
    if tuple(row[k] for k in ("served", "refused", "steady_min", "steady_max")) != expected:
        raise ValueError("incorrect workload counts")


def child_cpu_us():
    # This serial driver launches exactly one child per trial. Include
    # connection cleanup that continues after the client wave has ended.
    usage = resource.getrusage(resource.RUSAGE_CHILDREN)
    return round((usage.ru_utime + usage.ru_stime) * 1_000_000)


def compare(builds, output):
    output.mkdir()
    original = run.SERVERS["Rattle"]
    failed = False
    try:
        digests = {}
        for name, binary in builds.items():
            run.SERVERS["Rattle"] = [str(binary)]
            digests[name] = run.require_native()
            routes.main()
        if len(set(digests.values())) != 2:
            raise ValueError("identical executables")
        with (output / "samples.csv").open("x") as samples, (output / "attempts.csv").open("x") as attempts:
            writer = None
            summary = csv.writer(attempts, lineterminator="\n")
            summary.writerow(("work", "start", "build", "sha256", "periods", "misses", "process_cpu_us"))
            for work, (factory, periods, seconds) in WORKLOADS.items():
                for start, build in enumerate(ORDER):
                    run.SERVERS["Rattle"] = [str(builds[build])]
                    if run.require_native() != digests[build]:
                        raise ValueError("executable changed before trial")

                    def record(row):
                        nonlocal writer
                        sample = dict(work=work, start=start, build=build, **row)
                        if writer is None:
                            writer = csv.DictWriter(samples, sample.keys(), lineterminator="\n")
                            writer.writeheader()
                        writer.writerow(sample)
                        samples.flush()
                        check_work(work, row)

                    before = child_cpu_us()
                    rows, misses = run.soak("Rattle", periods, seconds, record, resources=True,
                                            traffic_factory=factory)
                    total = child_cpu_us() - before
                    if run.require_native() != digests[build]:
                        raise ValueError("executable changed during trial")
                    summary.writerow((work, start, build, digests[build], len(rows), len(misses), total))
                    attempts.flush()
                    print(work, start, build, misses, flush=True)
                    failed |= bool(misses)
    finally:
        run.SERVERS["Rattle"] = original
    return int(failed)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("retire", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    raise SystemExit(compare({"baseline": args.baseline, "retire": args.retire}, args.output))
