"""Check a single timeline from client wake to Blood worker and back."""
from argparse import ArgumentParser
from functools import partial
import gzip
from hashlib import sha256
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory, TemporaryFile
from typing import NamedTuple
from unittest.mock import patch

from tests.server.admission.client_runqueue import native, report
from tests.server.admission.resume_delay import report as restore
from tests.server.admission.sleep_return.run import adapted
from .. import dispatch, split
from ..gates import require
from . import public, service, vacancy_gate, wake_build

MARKED = "3148de2e44aff2aaa97be42e2bda83ac8c3dcb68e47286adb30253af4260e284"
PROBE = "e472dcf88aa5d98e8de045c3cb8ae53348b1eced99a1572437eb37b9c673e535"
PINS = dict(plain=vacancy_gate.MIRROR, server=MARKED, both=MARKED)


def order(reverse):
    plan = [(n, arm) for n in ("1", "2", "4") for arm in PINS]
    return plan[::-1] if reverse else plan


def capture(path, binaries, reverse):
    with TemporaryDirectory() as tmp, public.hosts(binaries[0].resolve(), PINS["plain"]) as plain, \
            public.hosts(binaries[1].resolve(), MARKED) as marked:
        probe = wake_build.helper(Path(tmp))
        require(sha256(probe.read_bytes()).hexdigest() == PROBE, "probe identity")
        measure = adapted(native.load(probe))
        with gzip.open(path, "xt") as out:
            for n, arm in order(reverse):
                app = (plain if arm == "plain" else marked)[n]
                busy = measure if arm == "both" else split.idle_slots.busy
                row = dict(name=n, arm=arm, sha256=PINS[arm], probe=PROBE if arm == "both" else None)
                with TemporaryFile() as log, patch.object(split, "listener", partial(split.listener, output=log)), \
                        patch.object(split.idle_slots, "busy", busy):
                    try:
                        row.update(split.trial(app, True, analyze=lambda trace: {"trace": trace}))
                    except (OSError, ValueError, AssertionError, RuntimeError) as error:
                        row["failure"] = repr(error)
                    log.seek(0)
                    row["marks"] = log.read().decode().splitlines()
                print(json.dumps(row), file=out, flush=True)
                print(n, arm, row.get("waiter_ms"), len(row["marks"]), row.get("failure", ""), flush=True)


def pauses(peer):
    previous = 0
    samples = []
    require(len(peer["sleep"]) == len(peer["markers"]) == 40, "missing pauses")
    for (start, end), mark in zip(peer["sleep"], peer["markers"], strict=True):
        require(type(mark) is list and len(mark) == 8, "marker shape")
        entry, deadline, woke, lo, hi, cpu, before, after = mark
        restore.classify([start, *mark[:6], end], "restore")
        previous = report._wait([before, after], previous)
        wrapper = entry - start + lo - woke + end - hi
        samples.append((woke - deadline, hi - lo, wrapper, cpu, after - before))
    # The final sleep follows the last suffix and can never delay that attempt.
    return tuple(map(sum, zip(*samples[:-1], strict=True)))


class Budget(NamedTuple):
    attempt: int
    wake: int
    restore: int
    wrapper: int
    cpu: int
    runnable: int
    before: int
    worker: int
    after: int
    other: int
    lead: int

    @property
    def overrun(self):
        return self.wake + self.restore + self.wrapper


def budgets(results, trace):
    records, vectors = [], []
    for (elapsed, spans), peer in zip(results, trace["clients"], strict=True):
        wake, bracket, wrapper, cpu, queued = pauses(peer)
        first = spans[:-1]
        before, queue, read, prepare, after = map(sum, zip(*(s[:5] for s in first), strict=True))
        worker = queue + read + prepare
        lead = trace["waiter"]["start"] - peer["sends"][1]
        rest = sum(attempt - end + begin - checked
                   for attempt, (begin, end), checked in zip(peer["sends"][2:], peer["sleep"][:-1],
                                                            peer["verified"][:-1], strict=True))
        records.append(Budget(elapsed, wake, bracket, wrapper, cpu, queued, before, worker, after, rest, lead))
        vectors.append(",".join(map(str, (*records[-1], elapsed-wake, elapsed-bracket, elapsed-worker))))
    subprocess.run(["lean", "-DwarningAsError=true", "--run", Path(__file__).with_name("WakeBudget.lean"),
                    *vectors], check=True)
    return records


def check(row, n, arm):
    require("failure" not in row and (row["name"], row["arm"], row["sha256"]) == (n, arm, PINS[arm]),
            "wrong trial or build")
    require(row["probe"] == (PROBE if arm == "both" else None), "probe pin")
    require(min(row[k] for k in ("client_cpu_ms", "server_cpu_ms", "peak_kib")) > 0, "process costs")
    trace = row["trace"]
    timing = dispatch.path(trace)
    require(split.idle_slots.LIMIT * 10**9 == dispatch.LIMIT and
            timing["elapsed"] == round(row["waiter_ms"] * split.MS) and
            row["passed"] is (timing["elapsed"] < dispatch.LIMIT), "deadline")
    require(all(("markers" in c) == (arm == "both") for c in trace["clients"]), "client clocks")
    if arm == "plain":
        require(row["marks"] == [], "unexpected server marks")
        return timing, []
    results = service.correlate(row)
    sums = service.budgets(results, trace)
    require(sums[0] == timing["elapsed"] - timing["tail"] and sums[-1] >= timing["floor"], "time partition")
    records = budgets(results, trace) if arm == "both" else []
    if records:
        require(min(records, key=lambda r: r.attempt).overrun == timing["excess"], "sleep partition")
    return timing, records


def replay(path, reverse):
    failed = False
    with gzip.open(path, "rt") as stream:
        for line, (n, arm) in zip(stream, order(reverse), strict=True):
            row = json.loads(line)
            timing, records = check(row, n, arm)
            failed |= not row["passed"]
            print(n, arm, *(round(row[k], 3) for k in ("waiter_ms", "server_cpu_ms", "client_cpu_ms", "peak_kib")),
                  "tail", round(timing["tail"] / split.MS, 3))
            if records:
                first = min(records, key=lambda r: r.attempt)
                print("first ms", {name: round(x / split.MS, 3) for name, x in first._asdict().items()})
                print("remove ms", {part: round(min(r.attempt - getattr(r, part) for r in records) / split.MS, 3)
                                    for part in ("wake", "restore", "worker")})
    return int(failed)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--capture", nargs=2, type=Path, metavar=("PLAIN", "MARKED"))
    parser.add_argument("--reverse", action="store_true")
    args = parser.parse_args()
    if args.capture:
        capture(args.path, args.capture, args.reverse)
    raise SystemExit(replay(args.path, args.reverse))
