"""Measure recovery after 36 equal upload waves per ordinary native process (#257)."""
import argparse
from contextlib import contextmanager
import csv
from pathlib import Path

from bench.soak import run
from bench.soak.rattle import routes
from ..burst.measure import trial
from ..burst.observer import _read
from ..report import require
from ..resident.measure import Sample, check_counts
from ..turnover.measure import PLAN as SHORT, payloads, prepare

PERIODS = 12
PLAN = {name: (factory, PERIODS, timeout) for name, (factory, _, timeout) in SHORT.items()}
SCHEDULE = (*PLAN, *reversed(PLAN))


class Snapshot(Sample):
    @contextmanager
    def __call__(self, pid, period, traffic):
        self.proc = Path("/proc") / str(pid)
        with super().__call__(pid, period, traffic):
            yield

    def quiet(self):
        # One read after the original quiet measurements, outside timed traffic.
        # Private dirty pages overlap anonymous pages. Never sum these columns.
        rss, anon, dirty, swap = _read(self.proc / "smaps_rollup", b"Rss", b"Anonymous",
                                       b"Private_Dirty", b"Swap")
        return dict(quiet_rollup_kib=rss, anon_kib=anon, private_dirty_kib=dirty, swap_kib=swap)


def recorder(stream):
    writer = None

    def record(row):
        nonlocal writer
        if writer is None:
            writer = csv.DictWriter(stream, row, lineterminator="\n")
            writer.writeheader()
        writer.writerow(row)
        stream.flush()

    return record


def series(work, start, digest, samples, waves, build="baseline"):
    observer = Snapshot()
    rows = []

    def record(row):
        saved = dict(work=work, start=start, build=build, **row, **observer.quiet())
        samples(saved)
        rows.append(saved)

    plan, settle = prepare(work, start, build, PLAN[work], waves)
    cpu, misses, over = trial(work, record, plan, observer, settle=settle, check_counts=check_counts)
    quiet = [row["quiet_kib"] for row in rows]
    # Preserve the original cold trial even when a later peak lifts the
    # denominator of the independent six-versus-six growth check.
    cold = max(quiet[1:3]) > quiet[0] * run.GROWTH
    last = max((i + 1 for i in range(1, PERIODS) if quiet[i] > quiet[i - 1]), default=0)
    quiet_over = any(row["quiet_rollup_kib"] > row["ceiling_kib"] for row in rows)
    print(work, start, build, "misses", misses, "over peak", over, "cold growth", cold,
          "quiet over", quiet_over, "last rise", last, flush=True)
    return dict(work=work, start=start, build=build, sha256=digest, process_cpu_us=cpu,
                misses=len(misses), over_peak=int(over), cold_miss=int(cold),
                last_rise=last, quiet_over=int(quiet_over))


def measure(builds, schedule, output):
    schedule = tuple(schedule)
    require(schedule and set(builds) == {build for _, build in schedule}, "unexpected builds")
    payloads()
    original = run.SERVERS["Rattle"]
    failed = False
    try:
        hashes = {}
        for build, binary in builds.items():
            run.SERVERS["Rattle"] = [str(binary.absolute())]
            hashes[build] = run.require_native()
            routes.main()
        require(len(set(hashes.values())) == len(builds), "identical binaries")
        output.mkdir()
        with ((output / "attempts.csv").open("x") as attempts,
              (output / "samples.csv").open("x") as samples,
              (output / "waves.csv").open("x") as waves):
            log, sample, wave = map(recorder, (attempts, samples, waves))
            for start, (work, build) in enumerate(schedule):
                run.SERVERS["Rattle"] = [str(builds[build].absolute())]
                digest = hashes[build]
                require(run.require_native() == digest, "binary changed")
                row = series(work, start, digest, sample, wave, build)
                require(run.require_native() == digest, "binary changed during trial")
                log(row)
                failed |= any(row[k] for k in ("misses", "over_peak", "cold_miss", "quiet_over"))
    finally:
        run.SERVERS["Rattle"] = original
    return int(failed)


def main(binary, output):
    return measure({"baseline": binary}, [(work, "baseline") for work in SCHEDULE], output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    raise SystemExit(main(args.binary, args.output))
