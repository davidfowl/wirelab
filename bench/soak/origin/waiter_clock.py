"""Linux diagnostic for a late 64-slot GET. The regular client deadline still applies."""
import argparse
import asyncio
import json
import select
from time import monotonic_ns

from bench.soak import run
from . import CONNECTIONS, WORKERS, admission, slots


def half_close(sock, start):
    # A second reader could consume the bytes under test. Poll only for a
    # remote half-close. Scheduling makes this an upper bound on arrival.
    with sock:
        poll = select.poll()
        poll.register(sock, select.POLLRDHUP)
        events = poll.poll(2 * slots.WINDOW_SECONDS * 1000)
        seen = monotonic_ns() - start
        if len(events) == 1:
            flags = events[0][1]
            if flags & select.POLLRDHUP and not flags & (select.POLLERR | select.POLLNVAL):
                return seen
    return None


async def capture(port, row):
    observer = None

    async def before_reply(waiter, start):
        nonlocal observer
        sock = waiter.writer.get_extra_info("socket").dup()
        observer = asyncio.get_running_loop().run_in_executor(None, half_close, sock, start)
        if row["delay_control"]:
            # Pause only the GET checker. The upload can still finish and
            # asyncio can receive bytes from both sockets.
            await asyncio.sleep(slots.WINDOW_SECONDS + .05)
            row["resumed_ns"] = monotonic_ns() - start

    await slots.check(port, CONNECTIONS, CONNECTIONS, row, before_reply=before_reply)
    row["fin_observed_ns"] = await observer


def verify(row):
    totals = row["outcomes"]
    if totals["Completed"] != CONNECTIONS + 2 or sum(totals.values()) != totals["Completed"]:
        raise ValueError("expected only completed uploads, one waiting GET and one credit query")
    if row["free"] != run.BUDGET or row["finished"] != CONNECTIONS or row["admitted"] != CONNECTIONS:
        raise ValueError("incomplete recovery")
    fin = row["fin_observed_ns"]
    if fin is None:
        raise ValueError("no independent half-close observation")
    row["deadline_met"] = slots.met_deadline(row)
    if row["delay_control"]:
        deadline = slots.WINDOW_SECONDS * 1_000_000_000
        dial_to_trigger = row["dial_to_get_ns"] - row["get_ns"]
        if row["deadline_met"] or not deadline <= row["resumed_ns"] <= row["get_head_ns"] <= row["get_ns"]:
            raise ValueError("delay did not cause a measured miss")
        if row["upload_ns"] >= deadline or dial_to_trigger + fin >= deadline:
            raise ValueError("cannot isolate the miss to the GET checker")
    elif not row["deadline_met"]:
        raise ValueError("waiter deadline missed")


def exercise(name, delay_control):
    row = dict(server=name, delay_control=delay_control, outcomes={}, drained=False)
    try:
        with admission.origin_server(name, WORKERS, run.BUDGET, connections=CONNECTIONS,
                                     totals=row["outcomes"]) as (port, _):
            asyncio.run(asyncio.wait_for(capture(port, row), 10))
        row["drained"] = True
        verify(row)
    finally:
        print(json.dumps(row), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("server", choices=run.SERVERS)
    parser.add_argument("--delay-control", action="store_true",
                        help="expect a client deadline miss despite a timely half-close")
    args = parser.parse_args()
    exercise(args.server, args.delay_control)
