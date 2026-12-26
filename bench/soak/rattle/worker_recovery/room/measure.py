"""Fixed-count native captures with different worker counts (#257)."""
import argparse
from pathlib import Path
from time import monotonic_ns
from unittest.mock import patch

from bench.soak import run
from bench.soak.rattle import routes
from ..burst.measure import trial
from ..long_run.measure import Snapshot, recorder
from ..report import require
from ..resident.measure import SLOTS, check_counts
from ..turnover.measure import PLAN, payloads, prepare

# Tiny uses the same chunk framing and full grant, with a one-byte payload.
WORK = dict(PLAN, tiny=PLAN["chunks_keep"])
COUNTS = (64, SLOTS + 1)
PAIRS = [(work, n) for work in WORK for n in COUNTS]
ORDER = PAIRS + PAIRS[::-1]


def schedule(paired):
    for i, (work, workers) in enumerate(ORDER):
        builds = ("baseline", "bounded") if paired else ("baseline",)
        # Invert binary order for the second visit to each workload.
        for build in builds if i % 2 == 0 else reversed(builds):
            yield work, workers, build


def capture(folder, binary, bounded=None):
    require(run.WORKERS == COUNTS[0], "changed baseline")
    payloads()
    payloads(1)
    failed = False
    binaries = {"baseline": binary}
    if bounded:
        binaries["bounded"] = bounded
    folder.mkdir()
    with (patch.dict(run.SERVERS),
          (folder / "attempts.csv").open("x") as attempts,
          (folder / "samples.csv").open("x") as samples,
          (folder / "waves.csv").open("x") as waves):
        attempt, sample, wave = map(recorder, (attempts, samples, waves))
        hashes = {}
        for build, path in binaries.items():
            run.SERVERS["Rattle"] = [str(path.absolute())]
            hashes[build] = run.require_native()
            routes.main()
        require(len(set(hashes.values())) == len(hashes), "identical binaries")
        for start, (work, workers, build) in enumerate(schedule(bounded is not None)):
            with patch.object(run, "WORKERS", workers):
                run.SERVERS["Rattle"] = [str(binaries[build].absolute())]
                digest = hashes[build]
                require(run.require_native() == digest, "binary changed")
                meta = dict(work=work, build=build, start=start, workers=workers)
                plan, settle = prepare(work, start, build, WORK[work], wave)
                if work == "tiny":
                    plan[0].upload_size = 1
                observer = Snapshot()
                rows = []

                def record(row):
                    saved = dict(**meta, **row, **observer.quiet())
                    sample(saved)
                    rows.append(saved)

                begin = monotonic_ns()
                cpu, misses, over = trial(work, record, plan, observer, settle=settle,
                                          check_counts=check_counts)
                end = monotonic_ns()
                require(run.require_native() == digest, "binary changed during trial")
                quiet_over = any(r["quiet_rollup_kib"] > r["ceiling_kib"] for r in rows)
                attempt(dict(**meta, sha256=digest, begin_ns=begin, end_ns=end,
                             process_cpu_us=cpu, misses=len(misses),
                             over_peak=int(over), quiet_over=int(quiet_over)))
                print(start, work, workers, build, misses, "sampled peak over", over,
                      "quiet rollup over", quiet_over, flush=True)
                failed |= bool(misses) or over or quiet_over
    return int(failed)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--bounded", type=Path)
    args = parser.parse_args()
    raise SystemExit(capture(args.folder, args.binary, args.bounded))
