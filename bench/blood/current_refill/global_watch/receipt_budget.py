"""Join the existing Linux receive probe to the Blood service clocks."""
from argparse import ArgumentParser
from functools import partial
import gzip
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryFile
from unittest.mock import patch

from tests.library import idle_slots
from tests.server.admission.receive_stamps import run, stamps
from .. import dispatch, split
from ..gates import require
from . import public, service, wake_budget

BUSY = idle_slots.busy


def stamped(*args, **kwargs):
    # observed() keeps the original workload but discards its return.
    # Preserve that exact return for split.trial's unrounded grade.
    result = []

    def measure(*a, **kw):
        result.append(BUSY(*a, **kw))

    with patch.object(idle_slots, "busy", measure):
        run.observed(*args, **kwargs)
    (outcome,) = result
    return outcome


def order(reverse):
    return ("4", "2", "1") if reverse else ("1", "2", "4")


def capture(path, binary, reverse):
    with public.hosts(binary.resolve(), wake_budget.MARKED) as apps, gzip.open(path, "xt") as out:
        for n in order(reverse):
            row = dict(name=n, arm="server", sha256=wake_budget.MARKED, probe=None)
            with TemporaryFile() as log, patch.object(split, "listener", partial(split.listener, output=log)), \
                    patch.object(idle_slots, "busy", stamped):
                try:
                    row.update(split.trial(apps[n], True, analyze=lambda trace: {"trace": trace}))
                except (OSError, ValueError, AssertionError, RuntimeError) as error:
                    row["failure"] = repr(error)
                log.seek(0)
                row["marks"] = log.read().decode().splitlines()
            print(json.dumps(row), file=out, flush=True)
            print(n, row.get("waiter_ms"), len(row["marks"]), row.get("failure", ""), flush=True)


def join(row):
    trace = row["trace"]
    before, after = trace["before"], trace["after"]
    packets, waiter = trace["packets"], trace["waiter"]
    clients = trace["clients"]
    keys = [str(c["port"]) for c in [*clients, waiter]]
    # The driver reconnects after an announced final response. The new
    # connection never carries an exchange and must have no samples.
    extra = [str(port) for c in clients for i, port in c.get("reconnected", []) if i == 40]
    require(len(set(keys+extra)) == len(keys+extra) and set(keys+extra) == set(packets)
            and all(packets[k] == [] for k in extra), "socket identity")
    results = service.correlate(row)
    fields = [line.split() for line in row["marks"]]
    initial_writes = [int(mark[7]) for mark in fields if int(mark[2]) == 0]
    vectors = []
    offset_lo, offset_hi = stamps.offsets(before, after)

    def first_write(start, end):
        # Initial GETs are serialized. The waiter is the only other
        # first response, after all eight initial ones are verified.
        write, = [t for t in initial_writes if start <= t <= end]
        return write

    def interval(stamp, write, verified):
        nonlocal offset_lo, offset_hi
        lo, hi = stamps.bounds(before, after, stamp, write, verified)
        # Retain the conservative bounds from the clock samples. Reject
        # a set that cannot be explained by a single offset for the run.
        offset_lo = max(offset_lo, stamp - verified)
        offset_hi = min(offset_hi, stamp - write)
        require(offset_lo <= offset_hi, "no common offset")
        values = (lo-write, hi-write, verified-hi, verified-lo)
        vectors.append(",".join(map(str, (write, lo, hi, verified, *values))))
        return values

    occupied = []
    for (attempt, spans), c in zip(results, clients, strict=True):
        require(before[2] <= c["sends"][0] and c["verified"][-1] <= after[0], "sample order")
        initial, *follow = packets[str(c["port"])]
        interval(initial, first_write(c["sends"][0], c["replies"][0]), c["replies"][0])
        matched = []
        for stamp, verified, span in zip(follow, c["verified"], spans, strict=True):
            # The fifth service interval is exactly write_at to verified.
            write = verified - span[4]
            matched.append(interval(stamp, write, verified))
        occupied.append((attempt, matched))
    require(before[2] <= waiter["connected"] <= waiter["received"] <= after[0], "waiter clocks")
    (stamp,) = packets[str(waiter["port"])]
    final = interval(stamp, first_write(waiter["connected"], waiter["received"]), waiter["received"])
    subprocess.run(["lean", "-DwarningAsError=true", "--run", Path(__file__).with_name("ReceiptBudget.lean"),
                    *vectors], check=True)
    return occupied, final[2:]


def earlier(occupied):
    # Compare the lower bound after receipt to the upper bound before it.
    phases = [s for _, spans in occupied for s in spans[:-1]]
    require(len(phases) == 8 * 39, "prior exchanges")
    return sum(high < low for _, high, low, _ in phases), tuple(map(sum, zip(*phases, strict=True)))


def replay(path, reverse):
    failed = False
    with gzip.open(path, "rt") as stream:
        for line, n in zip(stream, order(reverse), strict=True):
            row = json.loads(line)
            timing, _ = wake_budget.check(row, n, "server")
            failed |= not row["passed"]
            occupied, waiter = join(row)
            totals = [(attempt, *map(sum, zip(*intervals[:-1], strict=True))) for attempt, intervals in occupied]
            first = min(totals, key=lambda r: r[0])
            require(first[0] + timing["tail"] == timing["elapsed"], "first attempt")
            bounds = [min(r[0]-r[i] for r in totals) for i in (2, 1, 4, 3)]
            print(n, *(round(row[k], 3) for k in ("waiter_ms", "server_cpu_ms", "client_cpu_ms", "peak_kib")))
            print("later interval longer, totals ns", *earlier(occupied))
            print("first, to receipt, to verified, waiter verification ns", *first, *waiter)
            print("remove to receipt, to verified ns", *bounds)
    return int(failed)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--capture", type=Path)
    parser.add_argument("--reverse", action="store_true")
    args = parser.parse_args()
    if args.capture:
        capture(args.path, args.capture, args.reverse)
    raise SystemExit(replay(args.path, args.reverse))
