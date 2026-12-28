"""Measure the last announced response and the waiter using its slot."""
from argparse import ArgumentParser
from dataclasses import dataclass
import gzip
import json
from pathlib import Path
from time import monotonic_ns
from unittest.mock import patch

from . import service
from .service import dispatch, public, require, split

MARKED = "65bc2758a4bfb52fd4f19c7e0aa76a97dbd321ff3a8987a470510e9caa088c8e"
PINS = dict(plain=public.PIN, marked=MARKED)


def capture(file, binaries, reverse):
    run = split.trial
    client = split.idle_slots.Client
    close = client.close

    def observed(*args, **kwargs):
        closes = []

        def timestamp(peer):
            before = monotonic_ns()
            port = peer.peer.getsockname()[1]
            close(peer)
            closes.append([port, before, monotonic_ns()])

        with patch.object(client, "close", timestamp):
            return dict(run(*args, **kwargs), closes=closes)

    with patch.multiple(service, MARKED=MARKED, PINS=PINS), patch.object(split, "trial", observed):
        service.capture(file, binaries, reverse)


@dataclass(frozen=True)
class Visit:
    part: int
    previous: int
    shutdown: int
    freed: int
    took: int
    entered: int
    got: int
    accepted: int
    slot: int
    sequence: int
    count: int
    called: int
    start: int
    head: int
    write: int
    done: int

    def key(self):
        return self.part, self.slot, self.accepted


def associate(row):
    trace = row["trace"]
    waiter = trace["waiter"]
    clients = trace["clients"]
    initial, final = {}, {}
    for line in row["marks"]:
        v = Visit(*map(int, line.split()))
        require(0 <= v.part < int(row["name"]) and 0 <= v.slot < 8 // int(row["name"]), "seat")
        require(0 < v.took <= v.entered <= v.got <= v.accepted <= v.start <= v.head <= v.write <= v.done,
                "visit clocks")
        require(v.count == 1 and v.sequence in (0, 40) and 0 <= v.called <= v.start, "request")
        group = initial if v.sequence == 0 else final
        require(v.key() not in group, "duplicate")
        group[v.key()] = v

    require(len(initial) == 9 and len(final) == 8, "missing visit")
    owners = {}
    for client in clients:
        keys = [k for k, v in initial.items() if
                client["sends"][0] <= v.head <= v.write <= client["replies"][0]]
        require(len(keys) == 1 and keys[0] in final, "initial response")
        key = keys[0]
        first, last = initial.pop(key), final[key]
        require(first.took == last.took and first.got == last.got and
                client["sends"][-1] <= last.head <= last.write <= client["verified"][-1],
                "final response")
        owners[key] = client

    new, = initial.values()
    prior = (new.part, new.slot, new.previous)
    require(prior in owners, "unknown predecessor")
    peer, old = owners[prior], final[prior]
    require(peer.get("announced") == [40] and peer.get("reconnected", [[None]])[0][0] == 40,
            "unannounced handover")
    closes = [(before, after) for port, before, after in row["closes"] if port == peer["port"]]
    require(len(closes) == 1, "client close")
    before, after = closes[0]
    require(peer["verified"][-1] <= before <= after <= peer["replies"][-1], "close clock")
    require(before <= new.freed, "vacancy before client close began")
    start = waiter["start"]
    first_send = min(c["sends"][-1] for c in clients)
    times = (start, first_send, peer["sends"][-1], old.write, old.done, new.shutdown,
             new.freed, new.took, new.entered, new.got, new.accepted, new.start, new.head,
             new.write, waiter["received"])
    require(list(times) == sorted(times), "handover order")
    return times, before, after


def replay(file, reverse):
    failed = False
    require(split.idle_slots.LIMIT * 1e9 == dispatch.LIMIT, "changed deadline")
    with gzip.open(file, "rt") as stream:
        for line, (n, arm) in zip(stream, service.order(reverse), strict=True):
            row = json.loads(line)
            require("failure" not in row and (row["name"], row["arm"], row["sha256"])
                    == (n, arm, PINS[arm]), "trial")
            require(min(row[k] for k in ("client_cpu_ms", "server_cpu_ms", "peak_kib")) > 0, "cost")
            path = dispatch.path(row["trace"])
            require(path["elapsed"] == round(row["waiter_ms"] * split.MS)
                    and row["passed"] is (path["elapsed"] < dispatch.LIMIT), "deadline")
            failed |= not row["passed"]
            print(n, arm, *(round(row[k], 3) for k in ("waiter_ms", "server_cpu_ms", "client_cpu_ms", "peak_kib")),
                  "tail", round(path["tail"]/split.MS, 3))
            if arm == "plain":
                require(not row["marks"], "plain")
                continue
            times, before, after = associate(row)
            require(times[-1] - times[1] == path["tail"], "tail")
            print("steps us", *(round((b-a)/1000, 2) for a, b in zip(times[:-1], times[1:], strict=True)))
            print("close vs vacancy us", round((before-times[6])/1000, 2), round((after-times[6])/1000, 2))
    return int(failed)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    parser.add_argument("--capture", nargs=2, type=Path, metavar=("PLAIN", "MARKED"))
    parser.add_argument("--reverse", action="store_true")
    args = parser.parse_args()
    if args.capture:
        capture(args.file, args.capture, args.reverse)
    raise SystemExit(replay(args.file, args.reverse))
