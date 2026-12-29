"""Run #303 against one ordinary Blood example, keeping every failed gate."""
import argparse
from hashlib import sha256
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic_ns, process_time_ns

from bench.blood.current_refill.window import observe
from bench.blood.one_waiter.capture import burst
from bench.library import memory, process_clock
from tests.library import idle_slots
from .. import check
from ..clock.replay import require
from ..run import listener
from .busy import SLOTS
from .first_accept.replay import receipt_budget, split_budget
from .first_accept.vacancy import check_service, split_service
from .watch.batch.replay import sockets


def arrivals(app, slots, waiting):
    row = dict(slots=slots, waiting=waiting, **burst(app, slots, waiting))
    worst = max((end - begin for begin, _, end in row["stamps"]), default=0)
    print(f"{slots}/{waiting} retired {len(row['closed'])}, reused {row['reused']}, worst {worst} ns")
    sockets(row, slots, waiting)
    require(len(row["closed"]) == waiting, "extra retirement")


def busy(app, split, record):
    os.sched_setaffinity(0, {1})
    with listener(str(app)) as (process, port):
        require(process.args[2:] == ["0", str(SLOTS)], "wrong connection limit")
        os.sched_setaffinity(0, {0})
        trace = {"split": split, "measure_reuse": True} if record else None
        clock_data = {} if split and not record else None
        clock = process_clock(process.pid)
        cpu, client = clock(), process_time_ns()
        elapsed, gap = idle_slots.busy(port, SLOTS, split=split, trace=trace, split_clock=clock_data)
        spent, driver = clock() - cpu, process_time_ns() - client
        peak = memory(process.pid, "status", "VmHWM")
        print(f"wait {elapsed*1000:.6f} ms, max pause {gap:.3f} ms, server/client CPU {spent}/{driver} ns, peak {peak} KiB")
        if not split:
            require(elapsed < idle_slots.LIMIT, "admission deadline")
            return
        if record:
            print("split timing (ns)", split_budget(trace))
            waiter = trace["waiter"]
            final = [c["sends"][-1] for c in trace["clients"]]
        else:
            waiter, final = clock_data["waiter"], clock_data["final"]
        check_service(waiter["received"] - waiter["start"], split_service(waiter, final))


def receipts(app):
    """Additional diagnostic only. It changes the reader and can affect timing."""
    from tests.server.admission.receive_stamps import report, run

    os.sched_setaffinity(0, {1})
    with listener(str(app)) as (process, port):
        require(process.args[2:] == ["0", str(SLOTS)], "wrong connection limit")
        os.sched_setaffinity(0, {0})
        trace = dict(split=True, start_ns=monotonic_ns())
        run.observed(port, SLOTS, trace=trace, split=True)
        trace["end_ns"] = monotonic_ns()
    budget, samples = receipt_budget(trace)
    waiter = trace["waiter"]
    elapsed = waiter["received"] - waiter["start"]
    print(f"receipt diagnostic (ns) wait {elapsed}", budget, flush=True)
    report.prove(samples)
    final = [c["sends"][-1] for c in trace["clients"]]
    check_service(elapsed, split_service(waiter, final))


def returning(app, case):
    row = observe(app, case)
    print(f"{case} waiter {row['duration_ms']:.3f} ms")
    require(row["passed"] and len(row["checked"]) == SLOTS - 1, "return or waiter failed")


def handover(app):
    problem = check.fault(str(app), SLOTS, server="blood")
    require(problem is None, problem)


def qualify(app, *, stamps=False):
    cpus = os.sched_getaffinity(0)
    require(__debug__ and cpus == {0, 1}, "enable assertions and pin to CPUs 0,1")
    digest = sha256(app.read_bytes()).hexdigest()
    print("Blood SHA-256", digest)
    bursts = ((24, 1), (8, 0), (8, 6), (8, 7), (8, 8), (16, 3), (512, 8), (512, 65))
    cases = [(arrivals, n, q) for n, q in bursts]
    cases += [(returning, "return"), (returning, "quiet"), (handover,),
              (busy, False, False), (busy, True, False), (busy, True, True)]
    if stamps:
        cases.append((receipts,))
    failed = 0
    for run, *args in cases:
        if run is busy:
            print("busy", f"split={args[0]} record={args[1]}", flush=True)
        else:
            print(run.__name__, *args, flush=True)
        try:
            run(app, *args)
        except (AssertionError, OSError, ValueError) as error:
            print("FAIL", repr(error), flush=True)
            failed += 1
        finally:
            os.sched_setaffinity(0, cpus)
        require(sha256(app.read_bytes()).hexdigest() == digest, "changed executable")
    print(f"{failed} failures in {len(cases)} checks")
    return int(bool(failed))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("example", type=Path)
    parser.add_argument("--stamps", action="store_true",
                        help="also diagnose a split run with Linux x86-64 receive timestamps and Lean")
    args = parser.parse_args()
    # The common listener helper chooses the capacity arguments by language.
    with TemporaryDirectory() as tmp:
        app = Path(tmp) / "blood"
        app.symlink_to(args.example.resolve(strict=True))
        raise SystemExit(qualify(app, stamps=args.stamps))
