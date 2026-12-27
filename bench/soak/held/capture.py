"""Exercise the same public handlers with six incomplete uploads (#325)."""
import argparse
import asyncio
from contextlib import ExitStack
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic_ns
from unittest.mock import patch

from .. import run
from ..rattle.worker_recovery.compare import child_cpu_us
from ..rattle.worker_recovery.long_run.measure import Snapshot, recorder
from ..rattle.worker_recovery.progress import isolated
from ..rattle.worker_recovery.progress.capture import instrument
from ..rattle.worker_recovery.report import read, require
from ..rattle.worker_recovery.room.eight.refund.interval import measure

SERVERS = ("C#", "Blood", "Rattle")
FILES = ("starts", "periods", "waves", "windows", "bodies", "gets")


def schedule():
    # Each framing puts each server first, second and third. Reverse the
    # order for chunks. Each server sees one fixed and one chunked batch
    # per round. Rotate which framing runs first across rounds.
    for i in range(3):
        order = SERVERS[i:] + SERVERS[:i]
        groups = (("fixed", order), ("chunks", order[::-1]))
        for work, names in groups[::-1] if i % 2 else groups:
            for name in names:
                yield name, work


def digest(name):
    if name == "Rattle":
        return run.require_native()
    app = Path(run.SERVERS[name][-1])
    if name == "Blood":
        return sha256(app.read_bytes()).hexdigest()
    # Include the managed library as well as its application.
    return sha256(app.read_bytes() + app.with_name("Http11.dll").read_bytes()).hexdigest()


def settle(port, pid):
    # /settle forces a collection only on .NET. Use the same credit
    # check everywhere and leave reclamation to each runtime.
    require(asyncio.run(run.ask(port, b"/free")) == str(run.BUDGET).encode(), "settle credit")


def trial(log, start, name, work, pin, *, batches=1):
    require(digest(name) == pin, "binary changed")
    observer = Snapshot()
    gets, waves, periods = [], [], []
    base, count, watchdog = measure.scenario(work, start, "baseline", waves.append)

    def record(row):
        sample = observer.rows[row["period"]]
        measure.check_counts(work, row)
        periods.append(dict(**row, **{k: v for k, v in sample.items() if k != "period"},
                            **observer.quiet()))

    timed = instrument(base, gets, False)
    with TemporaryDirectory() as temp:
        folder = Path(temp)
        with isolated.driver(timed, gets, folder, work, "held") as traffic:
            begin = monotonic_ns()
            before = child_cpu_us()
            _, misses = run.soak(name, count * batches, watchdog, record, resources=True,
                                 traffic_factory=traffic, observe=observer, settle=settle)
            cpu = child_cpu_us() - before
            end = monotonic_ns()

        # Persist a complete start before launching the next process.
        for table in ("windows", "bodies"):
            for row in read(folder, f"{work}-{table}.csv"):
                log[table](dict(trial=start, **row))
    for row in gets:
        log["gets"](dict(start=start, **row))
    for row in periods:
        log["periods"](dict(start=start, **row))
    for row in waves:
        # Drop unused counters from the instrumented worker experiments.
        log["waves"]({k: v for k, v in row.items() if v != -1 or k in ("idle", "hits")})
    require(digest(name) == pin, "binary changed during trial")
    peak = max(r[k] for r in periods for k in (
        "rss_kib", "hwm_kib", "rollup_kib", "quiet_rollup_kib", "wave_peak_kib",
        "peak_kib", "quiet_kib", "before_settle_kib"))
    excess = peak > periods[0]["ceiling_kib"]
    log["starts"](dict(start=start, server=name, work=work, sha256=pin,
                       begin_ns=begin, end_ns=end, process_cpu_us=cpu,
                       peak=peak, misses=len(misses), over_plan=int(excess)))
    print(start, name, work, misses, "peak", peak, "over plan", excess, flush=True)
    return int(bool(misses) or excess)


def capture(folder):
    require(run.WORKERS == 64 and run.STEADY == 20 and run.BUDGET == 8 * run.LARGEST == 32 << 20,
            "changed workload")
    pins = {name: digest(name) for name in SERVERS}
    measure.payloads()
    measure.payloads(1)
    folder.mkdir()
    status = 0
    with ExitStack() as stack:
        log = {key: recorder(stack.enter_context((folder / f"{key}.csv").open("x"))) for key in FILES}
        for start, (name, work) in enumerate(schedule()):
            status |= trial(log, start, name, work, pins[name])
    (folder / "status").write_text(f"{status}\n")
    return status


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--rattle", type=Path, default=Path(run.SERVERS["Rattle"][0]))
    args = parser.parse_args()
    with patch.dict(run.SERVERS, Rattle=[str(args.rattle.resolve())]):
        raise SystemExit(capture(args.output))
