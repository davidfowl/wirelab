"""Sample the two native build variants during identical upload waves (#257)."""
import argparse
import csv
from pathlib import Path

from bench.soak import run
from bench.soak.rattle import routes
from bench.soak.rattle.retention.fixed import Fixed, ROUNDS
from bench.soak.rattle.worker_recovery.compare import check_work, child_cpu_us
from .observer import Observe


class Chunks(Fixed):
    payload, total = run.BIG, run.BIG_SUM

    async def reserve(self, peer):
        await peer.open()
        peer.writer.write(b"POST /sum HTTP/1.1\r\nHost: a\r\nExpect: 100-continue\r\n"
                          b"Transfer-Encoding: chunked\r\n\r\n")
        if (await peer.head())[0] != 100:
            raise AssertionError("missing chunked grant")

    async def finish(self, peer):
        size = len(self.payload)
        for at in range(0, size, 40_000):
            part = self.payload[at:at + 40_000]
            peer.writer.write(b"%x\r\n" % len(part) + part + b"\r\n")
        peer.writer.write(b"0\r\n\r\n")
        await peer.writer.drain()
        await peer.finish(*await peer.head(), b"%d %d" % (size, self.total))
        self.served += 1


class Tiny(Chunks):
    payload = b"x"
    total = run.checksum(payload)


ORDER = ("baseline", "grant", "grant", "baseline")
WORK = {"fixed": (Fixed, ROUNDS, 15), "chunks": (Chunks, ROUNDS, 15),
        "tiny": (Tiny, ROUNDS, 15), "mixed": (run.Traffic, 2, 5)}


def trial(name, record, scenario, observer, *, settle=None, check_counts=check_work):
    factory, periods, seconds = scenario
    high = 0

    def measured(row):
        nonlocal high
        sample = observer.rows[row["period"]]
        if row["period"] != sample["period"]:
            raise ValueError("wrong observation interval")
        high = max(high, row["quiet_kib"], row["before_settle_kib"], row["peak_kib"],
                   sample.get("initial_kib", 0), sample.get("wave_peak_kib", 0))
        if "samples" in sample:
            high = max(high, sample["rss_kib"], sample["hwm_kib"], sample["rollup_kib"])
        record(dict(row, **sample, high_kib=high))
        check_counts(name if name in ("mixed", "reconnect") else "fixed", row)

    before = child_cpu_us()
    rows, misses = run.soak("Rattle", periods, seconds, measured, resources=True,
                            traffic_factory=factory, observe=observer, settle=settle)
    cpu = child_cpu_us() - before
    if len(rows) != periods or len(observer.rows) != periods:
        raise ValueError("incomplete trial")
    return cpu, misses, high > rows[0]["ceiling_kib"]


def compare(builds, output, *, order=ORDER, observe=Observe, work=WORK, prepare=None,
            check_counts=check_work, preflight=None):
    output.mkdir()
    failed = False
    original = run.SERVERS["Rattle"]
    try:
        hashes = {}
        for name, binary in builds.items():
            run.SERVERS["Rattle"] = [str(binary)]
            hashes[name] = run.require_native()
            if preflight is None:
                routes.main()
            else:
                preflight(name)
        if set(hashes) != set(order) or len(set(hashes.values())) != len(hashes) or len(hashes) < 2:
            raise ValueError("expected distinct binaries")
        with (output / "samples.csv").open("x") as stream, (output / "attempts.csv").open("x") as log:
            writer = None
            summary = csv.writer(log, lineterminator="\n")
            summary.writerow(("work", "start", "build", "sha256", "process_cpu_us", "misses", "over_peak"))
            for name, scenario in work.items():
                for start, build in enumerate(order):
                    run.SERVERS["Rattle"] = [str(builds[build])]
                    if run.require_native() != hashes[build]:
                        raise ValueError("build changed")

                    def record(row):
                        nonlocal writer
                        sample = dict(work=name, start=start, build=build, **row)
                        if writer is None:
                            writer = csv.DictWriter(stream, sample, lineterminator="\n")
                            writer.writeheader()
                        writer.writerow(sample)
                        stream.flush()

                    plan, settle = (prepare(name, start, build, scenario) if prepare
                                    else (scenario, None))
                    cpu, misses, over = trial(name, record, plan, observe(), settle=settle,
                                              check_counts=check_counts)
                    if run.require_native() != hashes[build]:
                        raise ValueError("build changed during measurement")
                    summary.writerow((name, start, build, hashes[build], cpu, len(misses), int(over)))
                    log.flush()
                    print(name, start, build, misses, "over peak", over, flush=True)
                    failed |= bool(misses) or over
    finally:
        run.SERVERS["Rattle"] = original
    return int(failed)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("grant", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    raise SystemExit(compare({"baseline": args.baseline, "grant": args.grant}, args.output))
